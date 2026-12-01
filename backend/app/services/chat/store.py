"""Chat sessions and messages. A session belongs to one user; nobody else can read or post to it.

Answers are produced after the request returns (the local LLM can take a minute), one at a time:
the question is saved with a PENDING answer, `run()` fills it in, the screen polls.
"""

from __future__ import annotations

import logging
import threading
from datetime import date

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents import chat_orchestrator as orch
from app.models import ChatMessage, ChatSession, Project, utcnow

log = logging.getLogger(__name__)
_one_at_a_time = threading.Lock()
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
    if db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == s.id, ChatMessage.status == "PENDING")):
        raise ChatError("이전 질문의 답변을 만드는 중입니다. 끝난 뒤 다시 질문하세요.", 409)
    user_msg = ChatMessage(session_id=s.id, role="user", content=q, status="DONE", intent=dev["mode"] if dev else None, scope=dev)
    db.add(user_msg)
    db.flush()
    answer_msg = ChatMessage(session_id=s.id, role="assistant", content="", status="PENDING", created_at=utcnow())
    db.add(answer_msg)
    if s.title == DEFAULT_TITLE:
        s.title = q[:40] + ("…" if len(q) > 40 else "")
    s.updated_at = utcnow()
    db.commit()
    return user_msg, answer_msg


def _history(db: Session, session_id: str, before: ChatMessage) -> list[orch.Turn]:
    rows = [m for m in messages(db, session_id) if m.created_at < before.created_at or m.id == before.id]
    turns, pending_q = [], None
    for m in rows:
        if m.id == before.id:
            break
        if m.role == "user":
            pending_q = m
        elif pending_q is not None and m.status == "DONE":
            turns.append(orch.Turn(pending_q.content, m.content, m.scope))
            pending_q = None
    return turns


def run(session_factory, answer_id: str, *, today: date | None = None, chat=None) -> None:
    """Fills one PENDING answer. Runs outside the request; one answer at a time."""
    with _one_at_a_time, session_factory() as db:
        msg = db.get(ChatMessage, answer_id)
        if msg is None or msg.status != "PENDING":
            return
        s = db.get(ChatSession, msg.session_id)
        question = db.scalar(select(ChatMessage).where(ChatMessage.session_id == s.id, ChatMessage.role == "user", ChatMessage.created_at <= msg.created_at)
                             .order_by(ChatMessage.created_at.desc()).limit(1))
        try:
            from app.core import access  # noqa: PLC0415
            from app.models import User  # noqa: PLC0415

            # SI-K: what the asking user may see, read at answer time; role-based workspace PHASE 1: and may give to AI (ai.context)
            user = db.get(User, s.user_id)
            allowed = access.ai_project_ids(db, user)
            ctx = None
            if s.context_type == "DEV":  # PHASE 6: development support, re-checked now
                from app.services import dev_assist  # noqa: PLC0415

                pr = db.get(Project, s.project_id) if s.project_id else None
                if pr is None or (allowed is not None and pr.id not in allowed):
                    r = orch.Reply("확인 불가: 이 프로젝트를 더 이상 볼 수 없거나, 이 프로젝트 자료를 AI에 쓸 권한이 없습니다.", "RULE", "DEV", {"how": "NONE", "projects": []},
                                   insufficient=True)
                else:
                    req, material = dev_assist.split(question.content)
                    d = question.scope or {}
                    r = dev_assist.answer(db, user, pr, dev_assist.Ask(d.get("mode", "CODE_DRAFT"), req, material, d.get("work")), chat=chat)
            elif s.context_type:  # role-based workspace PHASE 5: a work item's AI panel, re-checked now
                from app.services import work_detail  # noqa: PLC0415

                ctx = work_detail.context(db, user, s.context_type, s.context_id or "", allowed)
                if ctx is None:
                    r = orch.Reply("확인 불가: 이 업무를 더 이상 볼 수 없거나, 이 프로젝트 자료를 AI 답변에 쓸 권한이 없습니다.", "RULE", "SEARCH",
                                   {"how": "NONE", "projects": []}, insufficient=True)
            if s.context_type != "DEV" and not (s.context_type and ctx is None):
                r = orch.answer(db, question.content, session_project_id=s.project_id, history=_history(db, s.id, question), today=today, chat=chat,
                                allowed=allowed, context=ctx)
        except Exception as exc:  # noqa: BLE001 - the answer must end in a visible state
            log.exception("Chat answer %s failed", answer_id)
            db.rollback()
            msg = db.get(ChatMessage, answer_id)
            msg.status, msg.content, msg.finished_at = "FAILED", f"답변을 만드는 중 오류가 발생했습니다: {type(exc).__name__}", utcnow()
            db.commit()
            return
        msg.content, msg.mode, msg.intent, msg.scope, msg.sources = r.content, r.mode, r.intent, r.scope, r.sources
        msg.general_knowledge, msg.insufficient, msg.notes, msg.llm_model, msg.seconds = r.general_knowledge, r.insufficient, r.notes, r.llm_model, r.seconds
        msg.status, msg.finished_at = "DONE", utcnow()
        db.commit()
        log.info("Chat answer %s: %s/%s, %d source(s), %.1fs", answer_id, r.mode, r.intent, len(r.sources), r.seconds or 0)


def fail_interrupted(db: Session) -> int:
    """Answers left PENDING by a restart can never finish."""
    n = db.execute(update(ChatMessage).where(ChatMessage.status == "PENDING")
                   .values(status="FAILED", content="서버가 다시 시작되어 답변을 만들지 못했습니다. 다시 질문해 주세요.", finished_at=utcnow())).rowcount
    db.commit()
    return n
