"""Personal AI chat (PHASE G, MODULE 07).

question → rules decide kind / project scope / period (app.services.chat.understand)
         → the user's own records, numbered [S#] (app.services.chat.retrieval)
         → local LLM answers ONLY from those records, general knowledge in a separate field
         → the answer is checked against the records (app.services.chat.verify)

The LLM is never asked when nothing was found ("확인 불가" without guessing), never for action
requests (the assistant does not send, change or delete anything), and never while a meeting
analysis is running (memory rule: one heavy AI task at a time) — then the records are listed as-is.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.project_memory_agent import sanitize
from app.ai import registry
from app.models import Job
from app.schemas.meeting import ACTIVE_JOB_STATUSES
from app.services import llm_service, prompt_service, settings_service
from app.services.chat import retrieval, understand as u, verify

log = logging.getLogger(__name__)

RECORD_CHARS = 9000  # whole <work_records> body (Korean ≈ 1.5 chars/token → well inside num_ctx)
HISTORY_TURNS = 2  # kept for reference: before PHASE 4 the last 2 turns, cut to 200 / 400 characters
# Conversational assistant PHASE 4: the conversation inside a fixed budget — the newest turns in full, the ones before as
# one line each. Records stay the larger share (RECORD_CHARS); both together stay well inside num_ctx 16384.
HISTORY_CHARS = 3200
RECENT_TURNS = 4
RECENT_Q, RECENT_A = 300, 600
EARLIER_TURNS = 10
EARLIER_Q, EARLIER_A = 100, 100
_REF_MARK = re.compile(r"\s*\[S\d+\]")
# words that point back at the conversation ("그건 누가 맡았어?", "아까 말한 …")
_REFERS_BACK = re.compile(r"(?:^|\s)(그|그건|그거|그게|그걸|그것|그중|그때|거기|해당|이전|아까|방금|앞서|위)(?=\s|$|[은는이가을를의에도요])")
WEEKDAY = "월화수목금토일"
KIND_KO = {u.STATUS: "진행 상황", u.TASKS: "업무", u.DECISIONS: "결정사항", u.ISSUES: "이슈", u.CHANGES: "일정 변경", u.SEARCH: "기록 검색",
           u.REPORT: "보고서 초안", u.GENERAL: "일반 질문", u.ACTION: "작업 요청"}
ACTION_REPLY = (
    "AI 어시스턴트는 메일 발송, 업무 상태 변경, 삭제, 승인 같은 작업을 직접 하지 않습니다. "
    "해당 화면에서 내용을 확인한 뒤 직접 처리해 주세요.\n"
    "- 업무 상태·담당자·마감일: ‘업무’ 화면\n- 회의록 메일 발송: 회의 화면의 ‘문서 · 이메일’ 탭(발송 전 확인 필요)\n"
    "- 결정·이슈 반영: 회의 화면의 ‘프로젝트 메모리’ 승인"
)


class ChatAnswer(BaseModel):
    answer: str = Field(description="업무 기록으로 확인되는 내용만, 문장마다 [S#] 근거")
    general_knowledge: str = Field(default="", description="일반 지식(사용자 기록 아님). 필요 없으면 빈 문자열")
    insufficient: bool = Field(default=False, description="기록이 질문에 답하기에 부족하면 true")


class GeneralAnswer(BaseModel):
    """For general-concept questions: the explanation comes first (field order steers generation) and must not be empty."""

    general_knowledge: str = Field(min_length=1, description="질문한 개념의 일반적인 설명 2~4문장 (사용자 기록 아님)")
    answer: str = Field(default="", description="업무 기록에 관련 내용이 있을 때만, 문장마다 [S#] 근거. 없으면 빈 문자열")
    insufficient: bool = False


class WorkAnswer(BaseModel):
    """PHASE 5, a work item's AI panel: facts from the records first, then the AI's suggestions in their own field."""

    answer: str = Field(description="기록으로 확인되는 사실만, 문장마다 [S#] 근거. 제안의 바탕이 되는 기록도 여기에 요약")
    general_knowledge: str = Field(default="", description="AI 제안(기록 아님): 질문이 제안·초안·예외 처리·테스트 케이스·검토를 요청하면 반드시 목록으로 작성")
    insufficient: bool = Field(default=False, description="기록이 질문에 답하기에 부족하면 true")


@dataclass
class Reply:
    content: str
    mode: str  # AI | RECORDS | RULE
    intent: str
    scope: dict
    sources: list[dict] = field(default_factory=list)
    general_knowledge: str | None = None
    insufficient: bool = False
    notes: list[str] = field(default_factory=list)
    llm_model: str | None = None
    seconds: float | None = None


@dataclass
class Turn:
    question: str
    answer: str
    scope: dict | None = None


def meeting_job_running(db: Session) -> bool:
    running = [s for s in ACTIVE_JOB_STATUSES if s != "PENDING"]
    return db.scalar(select(Job.id).where(Job.status.in_(running)).limit(1)) is not None


def _records_block(sources: list[retrieval.Source]) -> str:
    lines, used = [], 0
    for s in sources:
        line = f"[{s.ref}] (프로젝트: {sanitize(s.project_name, 80)}) {sanitize(s.title, 140)}" + (f" | {s.date}" if s.date else "") + f" | {sanitize(s.text, 440)}"
        if used + len(line) > RECORD_CHARS:
            break
        lines.append(line)
        used += len(line)
    return "<work_records>\n" + "\n".join(lines) + "\n</work_records>"


def _plain(answer: str) -> str:
    """An earlier answer without its citation numbers: [S3] then named another record than this turn's [S3]."""
    return _REF_MARK.sub("", answer or "")


def conversation_block(history: list[Turn]) -> tuple[str, dict]:
    """The conversation for the prompt and what went into it ({recent, earlier}). The newest turns in full (shortened),
    the ones before as a one-line digest, newest kept first when the budget runs out. Rebuilt for every answer from the
    turns the user may still give to AI (store._history) — nothing is stored."""
    if not history:
        return "", {"recent": 0, "earlier": 0}
    recent = [f"사용자: {sanitize(t.question, RECENT_Q)}\n비서: {sanitize(_plain(t.answer), RECENT_A)}" for t in history[-RECENT_TURNS:]]
    while len(recent) > 1 and sum(len(x) + 1 for x in recent) > HISTORY_CHARS * 3 // 4:
        recent.pop(0)
    left = HISTORY_CHARS - sum(len(x) + 1 for x in recent)
    earlier: list[str] = []
    for t in reversed(history[: len(history) - len(recent)][-EARLIER_TURNS:]):
        line = f"- {sanitize(t.question, EARLIER_Q)} → {sanitize(_plain(t.answer), EARLIER_A)}"
        if left - len(line) - 1 < 0:
            break
        earlier.insert(0, line)
        left -= len(line) + 1
    head = "이전 대화는 질문의 맥락을 알기 위한 것입니다. 사실과 근거 번호는 <work_records>에서만 가져오세요.\n"
    body = (f"앞선 대화 요지(오래된 순):\n" + "\n".join(earlier) + "\n최근 대화:\n" if earlier else "") + "\n".join(recent)
    return f"<conversation>\n{head}{body}\n</conversation>\n", {"recent": len(recent), "earlier": len(earlier)}


def _history_block(history: list[Turn]) -> str:
    return conversation_block(history)[0]


# not a subject: pointing words, question words, and endings of a spoken verb ("맡았어", "됐어", "언제야", "말한")
_NOT_TOPIC = re.compile(r"^(그|그건|그거|그게|그걸|그것|그중|그때|거기|해당|이전|아까|방금|앞서|위|누가|누구|언제|어디|왜|얼마|몇)|(어|야|지|니|까|요|한|던|냐)$"
                        r"|^(에서|에게|으로|부터|까지|관련|하기|하는|해서|되는|대한|대해|어떻게)$")


def subject_words(question: str, projects: list) -> list[str]:
    words = [w for w in u.topic_words(question, projects) if len(w) >= 2 and not _NOT_TOPIC.search(w)]
    return list(dict.fromkeys(words))


def refers_back(question: str, projects: list) -> bool:
    """A follow-up that needs the turn before to be searched: hardly a subject of its own ("그건 누가 맡았어?", "마감은
    언제야?"). One with its own subject ("아까 말한 서버 증설은?") is searched with its own words."""
    return len(subject_words(question, projects)) <= 1


def topic_before(turn: Turn, projects: list) -> str:
    """The subject of the turn before — its own words, or what it carried over itself (several follow-ups in a row)."""
    own = subject_words(turn.question, projects)
    if len(own) >= 2 or not (turn.scope or {}).get("topic"):
        return " ".join(own)[:80]
    return " ".join(dict.fromkeys([*own, *turn.scope["topic"].split()]))[:80]


ROLE_FOCUS = {"개발자": "구현 방법·예외 처리·오류 원인", "테스트 담당": "테스트 관점·재현 조건·검증 기준", "PM": "일정·위험·결정 사항",
              "PL": "영향 범위·작업 배정·기술 검토", "구성원": "해야 할 일과 일정", "관리자": "일정·위험·결정 사항"}


def _context_block(context) -> str:
    """Role-based workspace PHASE 5: the question comes from one work item's AI panel ([S1] = the item)."""
    if context is None:
        return ""
    role = context.role_label or "확인 안 됨"
    focus = ROLE_FOCUS.get(role)
    return (
        "<current_work>\n"
        f"이 질문은 '{sanitize(context.kind_label, 20)}: {sanitize(context.title, 140)}' 업무 화면에서 나왔습니다. 이 업무는 [S1]이고, "
        "바로 뒤의 기록들은 이 업무와 연결이 확정된 자료입니다.\n"
        f"질문자 역할: {role}" + (f" — {focus} 중심으로 답하세요." if focus else "") + "\n"
        "기록으로 확인되는 사실만 answer에 [S#]와 함께 쓰세요. 제안·초안·예시(예외 처리 제안, 테스트 케이스 초안, 코드 예시 등)는 "
        "기록이 아니므로 general_knowledge에 쓰세요. 기록을 바꾸거나 작업을 실행하겠다고 말하지 마세요.\n"
        "</current_work>\n"
    )


def with_context(pinned: list[retrieval.Source], found: list[retrieval.Source]) -> list[retrieval.Source]:
    """The work item and its confirmed neighbours first, then the search hits (minus the same records), renumbered S1…"""
    seen = {(s.kind, str(s.link)) for s in pinned}
    out = list(pinned) + [s for s in found if (s.kind, str(s.link)) not in seen]
    out = out[: retrieval.MAX_SOURCES]
    for i, s in enumerate(out, start=1):
        s.ref = f"S{i}"
    return out


def _user_prompt(question: str, kinds: list[str], scope: u.Scope, p: u.Period, sources: list[retrieval.Source], history: list[Turn], today: date,
                 context=None) -> str:
    names = ", ".join(x.name for x in scope.projects) or "(없음)"
    period = p.label + (f" ({p.start} ~ {p.end})" if p.start else "") + (" · 각 프로젝트의 가장 최근 회의" if p.last_meeting else "")
    return (
        f"오늘: {today.isoformat()} ({WEEKDAY[today.weekday()]})\n"
        f"질문 범위 프로젝트: {names}" + (" — 프로젝트별로 나누어 답하세요." if len(scope.projects) > 1 else "") + "\n"
        f"기간: {period}\n질문 종류: {', '.join(KIND_KO.get(k, k) for k in kinds)}\n"
        + ("이 질문은 일반 개념 질문입니다. `general_knowledge`에 일반적인 설명을 2~4문장으로 쓰고, 기록에 관련 내용이 있을 때만 `answer`에 근거와 함께 쓰세요.\n"
           if u.GENERAL in kinds else "")
        + _context_block(context)
        + _history_block(history)
        + _records_block(sources)
        + f"\n\n질문: {question.strip()}"
    )


def records_only(sources: list[retrieval.Source], limit: int = 20) -> str:
    """Answer without an LLM: the records themselves, grouped by project."""
    out, current = [], None
    for s in sources[:limit]:
        if s.project_name != current:
            current = s.project_name
            out.append(f"**{current}**")
        out.append(f"- {s.title}: {s.text}" + (f" ({s.date})" if s.date and s.date not in s.text else "") + f" [{s.ref}]")
    if len(sources) > limit:
        out.append(f"… 외 {len(sources) - limit}건")
    return "\n".join(out)


def answer(
    db: Session,
    question: str,
    *,
    session_project_id: str | None = None,
    history: list[Turn] | None = None,
    today: date | None = None,
    chat: Callable[..., tuple] | None = None,
    allowed: set[str] | None = None,
    context=None,
    progress: Callable[[str], None] | None = None,
    live: Callable[[str], None] | None = None,
    history_excluded: int = 0,
) -> Reply:
    """`live` (conversational assistant PHASE 3): told the model's raw output while it is written — only for a general
    question (kinds == [GENERAL], not a work item), whose explanation is general knowledge, never the user's records.
    `allowed` (SI-K): the project ids the asking user may see (None = every project, ADMIN).
    `context` (role-based workspace PHASE 5, services/work_detail.Context): a work item's AI panel — its records come first
    and the conversation stays in its project (the session's project)."""
    today = today or date.today()
    history = history or []
    kinds = u.intents(question)
    if kinds == [u.ACTION]:
        return Reply(ACTION_REPLY, "RULE", u.ACTION, {"how": "NONE", "projects": []})
    if context is not None and kinds == [u.GENERAL]:
        kinds = [u.SEARCH]  # about this work item: answered from its records, suggestions go to general_knowledge
    last = history[-1] if history else None
    # PHASE 4: "그 오류 원인은 뭐였지?" after a records question asks about those records, not for general knowledge
    if kinds == [u.GENERAL] and last and _REFERS_BACK.search(question) and (last.scope or {}).get("kinds", [u.SEARCH]) != [u.GENERAL] \
            and (last.scope or {}).get("how") not in (None, "NONE"):
        kinds = [u.SEARCH]

    scope = u.scope(db, question, session_project_id, allowed)
    # Follow-up without a project name ("그중 지연된 건?") keeps the projects the previous question named — also after
    # several follow-ups in a row (PHASE 4).
    if scope.how == "ALL" and history and (prev := history[-1].scope) and prev.get("how") in ("MENTIONED", "FOLLOW_UP"):
        from app.models import Project  # noqa: PLC0415

        kept = [p for p in (db.get(Project, x["id"]) for x in prev.get("projects", [])) if p is not None and (allowed is None or p.id in allowed)]
        if kept:
            scope = u.Scope(kept, "FOLLOW_UP")
    p = u.period(question, today)
    scope_info = scope.as_dict() | {"period": p.as_dict(), "kinds": kinds}
    # PHASE 4: a follow-up also searches with the subject of the turn before ("그건 누가 맡았어?" → CheckMATE 오류),
    # within this answer's projects only
    # (not from a general-knowledge turn: "REST란?" says nothing about which records "그건" means)
    follow = (bool(last) and context is None and kinds != [u.GENERAL] and scope.how != "MENTIONED"
              and (last.scope or {}).get("kinds") != [u.GENERAL] and refers_back(question, scope.projects))
    before = topic_before(last, scope.projects) if follow else ""
    _, used_ctx = conversation_block(history)
    if history or history_excluded:
        scope_info["context"] = used_ctx | {"excluded": history_excluded, "follow_up": follow, "topic_from_before": before or None}
    scope_info["topic"] = " ".join(dict.fromkeys([*subject_words(question, scope.projects), *before.split()]))[:80] or None
    notes = [scope.note] if scope.note else []
    if kinds == [u.REPORT]:
        notes.append("채팅 답변은 간단한 초안입니다. 버전 관리·DOCX/PDF 내보내기가 되는 정식 보고서 기능은 다음 단계(보고서)에서 제공합니다.")
    if scope.foreign_only and not scope.projects:  # SI-K: the session's project is no longer visible to the user
        return Reply(f"확인 불가: {scope.note} 새 대화를 시작하거나 프로젝트 관리자에게 구성원 등록을 요청하세요.", "RULE", kinds[0], scope_info, insufficient=True)
    if not scope.projects and kinds != [u.GENERAL]:
        if allowed is not None:  # SI-K: a user who is in no project yet
            return Reply("확인 불가: 볼 수 있는 프로젝트가 없습니다. 프로젝트 구성원으로 등록되면 업무 기록으로 답할 수 있습니다.", "RULE", kinds[0], scope_info,
                         insufficient=True, notes=notes)
        return Reply("확인 불가: 등록된 프로젝트가 없습니다. 프로젝트를 만들고 회의를 연결하면 업무 기록으로 답할 수 있습니다.", "RULE", kinds[0], scope_info,
                     insufficient=True, notes=notes)

    if scope.foreign_only:
        return Reply(f"{scope.note} 다른 프로젝트를 물어보려면 범위를 바꾸거나 새 대화를 시작하세요.", "RULE", kinds[0], scope_info, insufficient=True)
    sources = retrieval.gather(db, question, kinds, scope, p, today=today, also=before or None)
    if context is not None:
        sources = with_context(context.sources, sources)
        scope_info["work"] = {"kind": context.kind_label, "title": context.title}
    src_dicts = [s.as_dict() for s in sources]
    where = f"{', '.join(x.name for x in scope.projects) if scope.how != 'ALL' else '전체 프로젝트'} · {p.label}"
    if not sources and kinds != [u.GENERAL]:
        return Reply(f"확인 불가: {where}에서 이 질문과 관련된 기록을 찾지 못했습니다. 프로젝트나 기간을 바꾸거나, 기록에 쓰인 단어로 다시 질문해 보세요.",
                     "RULE", kinds[0], scope_info, insufficient=True, notes=notes)
    if meeting_job_running(db):
        notes.append("회의 분석이 진행 중이어서 AI 요약 없이 찾은 기록만 보여 드립니다(메모리 보호를 위해 AI 작업은 한 번에 하나씩 실행합니다).")
        return Reply(records_only(sources) or "관련 기록이 없습니다.", "RECORDS", kinds[0], scope_info, src_dicts, notes=notes)

    model, _ = settings_service.llm_model(db)
    if progress:  # PHASE 2: the records are found, the model writes now
        progress("GENERATE")
    system = prompt_service.render("work_assist" if context is not None else "chat_system")
    user = _user_prompt(question, kinds, scope, p, sources, history, today, context)
    call = chat or registry.llm().chat_json
    t0 = time.perf_counter()
    try:
        schema = WorkAnswer if context is not None else GeneralAnswer if kinds == [u.GENERAL] else ChatAnswer
        streams = live is not None and context is None and kinds == [u.GENERAL]
        token = llm_service.ON_PARTIAL.set(live) if streams else None
        try:
            result, _stats = call(system=system, user=user, schema=schema, model=model, purpose="chat")
        finally:
            if token is not None:
                llm_service.ON_PARTIAL.reset(token)
    except llm_service.LLMError as exc:
        log.warning("Chat LLM failed: %s", exc)
        notes.append(f"AI 답변을 만들지 못해 찾은 기록만 보여 드립니다: {exc}")
        return Reply(records_only(sources) or "관련 기록이 없습니다.", "RECORDS", kinds[0], scope_info, src_dicts, notes=notes)
    seconds = round(time.perf_counter() - t0, 1)
    if progress:
        progress("VERIFY")

    refs = {s.ref for s in sources}
    raw = re.sub(r"\[general_knowledge\]", "", result.answer or "", flags=re.IGNORECASE)
    general = (result.general_knowledge or "").strip() or None
    if kinds == [u.GENERAL] and not verify.REF.search(raw):
        raw = ""  # an uncited "answer" to a general question is general knowledge, shown only in its own field
    checked = verify.check(raw, refs, {s.ref: f"{s.text} {s.date or ''}" for s in sources})
    notes += checked.notes
    insufficient = result.insufficient
    content = checked.text
    if not sources or (kinds == [u.GENERAL] and not checked.used):  # general question, nothing in the user's records
        content = "업무 기록에서는 관련 내용을 찾지 못했습니다."
        insufficient = False
    elif not checked.used:
        insufficient = True
        if checked.unbacked_lines:
            notes.append("답변에 기록 근거가 하나도 없어 ‘근거 부족’으로 표시했습니다. 아래 참고 기록을 직접 확인하세요.")
    if not content:
        content = ("기록으로 바로 확인되는 내용은 없습니다. 아래 AI 제안은 기록이 아니므로 검토 후 사용하세요." if context is not None and general
                   else "확인 불가: 기록으로 답할 수 있는 내용이 없습니다.")
        insufficient = True
    used = set(checked.used)
    # The most relevant search hits must not silently disappear (e.g. a meeting decision that
    # contradicts a document): any top-2 hit per project the answer did not cite is named here.
    missed = [s for s in sources if s.rank is not None and s.rank < 2 and s.ref not in used]
    if used and missed:
        notes.append("답변에 인용되지 않은 관련도 높은 기록이 있습니다. 함께 확인하세요: "
                     + "; ".join(f"[{s.ref}] {s.title} — {s.text[:80]}" for s in missed))
    for d in src_dicts:
        d["cited"] = d["ref"] in used
    return Reply(content, "AI", kinds[0], scope_info, src_dicts, general, insufficient, notes, model, seconds)
