"""Chat sessions and messages. A session belongs to one user; nobody else can read or post to it.

Answers are produced after the request returns (the local LLM can take a minute), one at a time:
the question is saved with a PENDING answer, `run()` fills it in, the screen polls.
PHASE 2: an answer never stays PENDING — restart (`fail_interrupted`), orphans (`recover_orphans`), stop (`cancel`, CANCELLED),
retry (`retry`, same row, attempt + 1); `stage` says where it is (QUEUED · SEARCH · GENERATE · VERIFY).
"""

from __future__ import annotations

import logging
import threading
from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.agents import chat_orchestrator as orch
from app.services.chat import events
from app.models import ChatMessage, ChatSession, Project, utcnow

log = logging.getLogger(__name__)
_one_at_a_time = threading.Lock()
# PHASE 2 (one backend process, see scripts/run-service.sh): answers this process will run or is running, and stop requests
_registry_lock = threading.Lock()
_ACTIVE: set[str] = set()
_STOP: set[str] = set()
_ask_lock = threading.Lock()
# PHASE 3: the general-knowledge explanation of an answer while the model writes it (a draft, never saved)
_PARTIAL: dict[str, str] = {}
# wakes event streams when an answer's draft, stage or state changes (instead of waiting for the next poll)
_changed = threading.Condition(_registry_lock)
DEFAULT_TITLE = "새 대화"


class ChatError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def get_session(db: Session, session_id: str, user_id: str) -> ChatSession:
    s = db.get(ChatSession, session_id)
    if s is None or s.user_id != user_id:  # another user's session looks the same as a missing one
        raise ChatError("대화를 찾을 수 없습니다.", 404)
    return s


def _check_project(db: Session, project_id: str | None) -> None:
    if project_id and db.get(Project, project_id) is None:
        raise ChatError("프로젝트를 찾을 수 없습니다.", 404)


def create_session(db: Session, user_id: str, project_id: str | None, title: str | None) -> ChatSession:
    _check_project(db, project_id)
    s = ChatSession(user_id=user_id, project_id=project_id, title=(title or "").strip()[:200] or DEFAULT_TITLE)
    db.add(s)
    db.commit()
    return s


def work_session(db: Session, user_id: str, project_id: str, kind: str, oid: str, title: str, *, create: bool) -> ChatSession | None:
    """Role-based workspace PHASE 5: the user's conversation about one work item (one per user and item)."""
    s = db.scalar(select(ChatSession).where(ChatSession.user_id == user_id, ChatSession.context_type == kind, ChatSession.context_id == oid)
                  .order_by(ChatSession.updated_at.desc()).limit(1))
    if s is None and create:
        s = ChatSession(user_id=user_id, project_id=project_id, title=f"업무: {title}"[:200], context_type=kind, context_id=oid)
        db.add(s)
        db.commit()
    elif s is not None and s.project_id != project_id:  # the item moved to another project: the conversation follows it
        s.project_id = project_id
        db.commit()
    return s


def list_sessions(db: Session, user_id: str) -> list[ChatSession]:
    return list(db.scalars(select(ChatSession).where(ChatSession.user_id == user_id).order_by(ChatSession.updated_at.desc()).limit(200)))


def messages(db: Session, session_id: str) -> list[ChatMessage]:
    return list(db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at, ChatMessage.role.desc())))


def update_session(db: Session, s: ChatSession, *, title: str | None, project_id: str | None, fields: set[str]) -> ChatSession:
    if "title" in fields:
        t = (title or "").strip()
        if not t:
            raise ChatError("대화 제목을 입력하세요.", 422)
        s.title = t[:200]
    if "project_id" in fields:
        if s.context_type and project_id != s.project_id:
            raise ChatError("업무 화면에서 시작한 대화는 그 업무의 프로젝트로 범위가 고정됩니다.", 422)
        _check_project(db, project_id)
        s.project_id = project_id
    s.updated_at = utcnow()
    db.commit()
    return s


def ask(db: Session, s: ChatSession, question: str, *, dev: dict | None = None) -> tuple[ChatMessage, ChatMessage]:
    """`dev` (PHASE 6): the development-support request ({"mode", "work"}), kept on the question; only the /dev route sends it."""
    q = question.strip()
    if not q:
        raise ChatError("질문을 입력하세요.", 422)
    if (s.context_type == "DEV") != (dev is not None):
        raise ChatError("개발 지원 요청은 개발 지원 화면에서 새로 보내 주세요." if s.context_type == "DEV" else "잘못된 요청입니다.", 409)
    with _ask_lock:  # PHASE 2: two submits at the same moment must not both pass the check below
        if _has_pending(db, s):
            raise ChatError("이전 질문의 답변을 만드는 중입니다. 끝난 뒤 다시 질문하세요.", 409)
        user_msg = ChatMessage(session_id=s.id, role="user", content=q, status="DONE", intent=dev["mode"] if dev else None, scope=dev)
        db.add(user_msg)
        db.flush()
        answer_msg = ChatMessage(session_id=s.id, role="assistant", content="", status="PENDING", created_at=utcnow(), stage="QUEUED", attempt=1)
        db.add(answer_msg)
        if s.title == DEFAULT_TITLE:
            s.title = q[:40] + ("…" if len(q) > 40 else "")
        s.updated_at = utcnow()
        db.commit()
        with _registry_lock:
            _ACTIVE.add(answer_msg.id)
    return user_msg, answer_msg


def _has_pending(db: Session, s: ChatSession) -> bool:
    db.expire_all()
    return db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == s.id, ChatMessage.status == "PENDING").limit(1)) is not None


# PHASE 4: how many of the newest finished turns are looked at for a follow-up (each permission check may read records)
HISTORY_LOOK_BACK = 30


def _history(db: Session, s: ChatSession, before: ChatMessage, user=None, allowed: set[str] | None = None) -> tuple[list[orch.Turn], int]:
    """Earlier turns for the follow-up, oldest first, and how many were left out. A turn whose answer drew on records the
    user may no longer give to AI, from another project than the conversation's, or of unknown provenance is left out
    (services/chat/visibility.py). Only the newest turns are looked at: as many as the prompt can hold."""
    from app.services.chat import visibility  # noqa: PLC0415

    rows = [m for m in messages(db, s.id) if m.created_at < before.created_at or m.id == before.id]
    pairs, pending_q = [], None
    for m in rows:
        if m.id == before.id:
            break
        if m.role == "user":
            pending_q = m
        elif pending_q is not None and m.status == "DONE":
            pairs.append((pending_q, m))
            pending_q = None
    want = orch.RECENT_TURNS + orch.EARLIER_TURNS
    turns, excluded, cache = [], 0, {}
    for q, m in reversed(pairs[-HISTORY_LOOK_BACK:]):
        if len(turns) >= want:
            break
        if visibility.usable(db, user, s, m, allowed, cache):
            turns.append(orch.Turn(q.content, m.content, m.scope))
        else:
            excluded += 1
    return list(reversed(turns)), excluded


def run(session_factory, answer_id: str, *, today: date | None = None, chat=None) -> None:
    """Fills one PENDING answer. Runs outside the request; one answer at a time. A stop request (cancel) is honoured
    while waiting, between Ollama chunks, and before the result is saved (a late result is dropped)."""
    from app.services import llm_service  # noqa: PLC0415

    try:
        with _one_at_a_time, session_factory() as db:
            msg = db.get(ChatMessage, answer_id)
            if msg is None or msg.status != "PENDING":
                return
            msg.stage, msg.started_at = "SEARCH", utcnow()
            db.commit()
            notify_change()
            s = db.get(ChatSession, msg.session_id)
            question = db.scalar(select(ChatMessage).where(ChatMessage.session_id == s.id, ChatMessage.role == "user", ChatMessage.created_at <= msg.created_at)
                                 .order_by(ChatMessage.created_at.desc()).limit(1))

            def progress(stage: str) -> None:
                if not stop_requested(answer_id) and msg.status == "PENDING" and msg.stage != stage:
                    msg.stage = stage
                    db.commit()
                    notify_change()

            def live(raw: str) -> None:
                text = events.partial_field(raw, "general_knowledge")
                if text and not stop_requested(answer_id):
                    set_partial(answer_id, text)

            token = llm_service.STOP_CHECK.set(lambda: stop_requested(answer_id))
            try:
                r = _answer(db, s, question, today=today, chat=chat, progress=progress, live=live)
            except Exception as exc:  # noqa: BLE001 - the answer must end in a visible state
                log.exception("Chat answer %s failed", answer_id)
                db.rollback()
                msg = db.get(ChatMessage, answer_id)
                if msg.status == "PENDING":
                    msg.status, msg.stage = "FAILED", None
                    msg.content, msg.finished_at = f"답변을 만드는 중 오류가 발생했습니다: {type(exc).__name__}", utcnow()
                    db.commit()
                return
            finally:
                llm_service.STOP_CHECK.reset(token)
            db.refresh(msg)
            if msg.status != "PENDING" or stop_requested(answer_id):  # stopped meanwhile: the result is dropped
                if msg.status == "PENDING":
                    _mark_cancelled(msg)
                    db.commit()
                return
            msg.content, msg.mode, msg.intent, msg.scope, msg.sources = r.content, r.mode, r.intent, r.scope, r.sources
            msg.general_knowledge, msg.insufficient, msg.notes, msg.llm_model, msg.seconds = r.general_knowledge, r.insufficient, r.notes, r.llm_model, r.seconds
            msg.status, msg.stage, msg.finished_at = "DONE", None, utcnow()
            db.commit()
            log.info("Chat answer %s: %s/%s, %d source(s), %.1fs", answer_id, r.mode, r.intent, len(r.sources), r.seconds or 0)
    finally:
        with _registry_lock:
            _ACTIVE.discard(answer_id)
            _STOP.discard(answer_id)
            _PARTIAL.pop(answer_id, None)
            _changed.notify_all()


def _answer(db: Session, s: ChatSession, question: ChatMessage, *, today, chat, progress, live=None) -> orch.Reply:
    from app.core import access  # noqa: PLC0415
    from app.models import User  # noqa: PLC0415

    # SI-K: what the asking user may see, read at answer time; role-based workspace PHASE 1: and may give to AI (ai.context)
    user = db.get(User, s.user_id)
    allowed = access.ai_project_ids(db, user)
    if s.context_type == "DEV":  # PHASE 6: development support, re-checked now
        from app.services import dev_assist  # noqa: PLC0415

        pr = db.get(Project, s.project_id) if s.project_id else None
        if pr is None or (allowed is not None and pr.id not in allowed):
            return orch.Reply("확인 불가: 이 프로젝트를 더 이상 볼 수 없거나, 이 프로젝트 자료를 AI에 쓸 권한이 없습니다.", "RULE", "DEV", {"how": "NONE", "projects": []},
                              insufficient=True)
        req, material = dev_assist.split(question.content)
        d = question.scope or {}
        return dev_assist.answer(db, user, pr, dev_assist.Ask(d.get("mode", "CODE_DRAFT"), req, material, d.get("work")), chat=chat, progress=progress)
    ctx = None
    if s.context_type:  # role-based workspace PHASE 5: a work item's AI panel, re-checked now
        from app.services import work_detail  # noqa: PLC0415

        ctx = work_detail.context(db, user, s.context_type, s.context_id or "", allowed)
        if ctx is None:
            return orch.Reply("확인 불가: 이 업무를 더 이상 볼 수 없거나, 이 프로젝트 자료를 AI 답변에 쓸 권한이 없습니다.", "RULE", "SEARCH",
                              {"how": "NONE", "projects": []}, insufficient=True)
    history, excluded = _history(db, s, question, user, allowed)
    return orch.answer(db, question.content, session_project_id=s.project_id, history=history, today=today,
                       chat=chat, allowed=allowed, context=ctx, progress=progress, live=live, history_excluded=excluded)


# ---- Conversational assistant PHASE 3: the draft while it is written -----------------------------------------------------------


def set_partial(answer_id: str, text: str) -> None:
    with _registry_lock:
        _PARTIAL[answer_id] = text
        _changed.notify_all()


def notify_change() -> None:
    with _registry_lock:
        _changed.notify_all()


def wait_change(timeout: float) -> None:
    """Returns when an answer changed (draft · stage · finished) or after `timeout` seconds."""
    with _registry_lock:
        _changed.wait(timeout)


def clear_partial(answer_id: str) -> None:
    with _registry_lock:
        _PARTIAL.pop(answer_id, None)


def partial(answer_id: str) -> str | None:
    with _registry_lock:
        return _PARTIAL.get(answer_id)


def latest_pending_id(db: Session, session_id: str) -> str | None:
    return db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == session_id, ChatMessage.role == "assistant", ChatMessage.status == "PENDING")
                     .order_by(ChatMessage.created_at.desc()).limit(1))


# ---- Conversational assistant PHASE 2: stop, retry, orphans ------------------------------------------------------------------------

STOPPED_TEXT = "중지했습니다."
ORPHAN_TEXT = "답변을 만들던 작업이 중단되었습니다. 다시 시도하세요."


def stop_requested(answer_id: str) -> bool:
    with _registry_lock:
        return answer_id in _STOP


def _mark_cancelled(msg: ChatMessage) -> None:
    msg.status, msg.stage, msg.content, msg.finished_at = "CANCELLED", None, STOPPED_TEXT, utcnow()
    msg.mode, msg.sources, msg.general_knowledge, msg.notes = None, None, None, None


def own_answer(db: Session, message_id: str, user_id: str) -> tuple[ChatSession, ChatMessage]:
    m = db.get(ChatMessage, message_id)
    s = db.get(ChatSession, m.session_id) if m is not None else None
    if m is None or s is None or s.user_id != user_id or m.role != "assistant":
        raise ChatError("답변을 찾을 수 없습니다.", 404)
    return s, m


def cancel(db: Session, m: ChatMessage) -> ChatMessage:
    """Stops an answer: waiting → never starts; writing → the Ollama call is closed; finished meanwhile → its result is dropped."""
    if m.status != "PENDING":
        raise ChatError("멈출 답변이 없습니다(이미 끝났거나 멈췄습니다).", 409)
    with _registry_lock:
        _STOP.add(m.id)
        _PARTIAL.pop(m.id, None)
    _mark_cancelled(m)
    db.commit()
    notify_change()
    return m


def retry(db: Session, s: ChatSession, m: ChatMessage) -> ChatMessage:
    """Makes a FAILED / CANCELLED answer again, in the same place of the conversation (attempt + 1)."""
    if m.status not in ("FAILED", "CANCELLED"):
        raise ChatError("실패했거나 멈춘 답변만 다시 시도할 수 있습니다.", 409)
    with _ask_lock:
        if _has_pending(db, s):
            raise ChatError("이 대화에서 답변을 만드는 중입니다. 끝난 뒤 다시 시도하세요.", 409)
        m.status, m.stage, m.started_at, m.finished_at = "PENDING", "QUEUED", None, None
        m.content, m.mode, m.scope, m.sources, m.general_knowledge, m.notes, m.insufficient = "", None, None, None, None, None, False
        m.llm_model, m.seconds, m.attempt = None, None, (m.attempt or 1) + 1
        with _registry_lock:
            _STOP.discard(m.id)
            _ACTIVE.add(m.id)
        s.updated_at = utcnow()
        db.commit()
    return m


def recover_orphans(db: Session, session_id: str) -> int:
    """PENDING answers this process is not working on (e.g. the thread died) can never finish: mark them FAILED."""
    with _registry_lock:
        active = set(_ACTIVE)
    stale = [m for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.status == "PENDING")) if m.id not in active]
    for m in stale:
        m.status, m.stage, m.content, m.finished_at = "FAILED", None, ORPHAN_TEXT, utcnow()
    if stale:
        db.commit()
        log.warning("Marked %d orphaned chat answer(s) of session %s as FAILED", len(stale), session_id)
    return len(stale)


def queue_ahead(db: Session, m: ChatMessage) -> int:
    """How many answers (of anyone) wait or run before this one."""
    return int(db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.status == "PENDING", ChatMessage.role == "assistant",
                                                                            ChatMessage.created_at < m.created_at)) or 0)


def fail_interrupted(db: Session) -> int:
    """Answers left PENDING by a restart can never finish."""
    n = db.execute(update(ChatMessage).where(ChatMessage.status == "PENDING")
                   .values(status="FAILED", stage=None, content="서버가 다시 시작되어 답변을 만들지 못했습니다. 다시 시도하세요.", finished_at=utcnow())).rowcount
    db.commit()
    return n
