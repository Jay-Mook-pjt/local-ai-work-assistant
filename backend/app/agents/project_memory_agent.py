"""Project Memory Agent (PHASE 8-5): brings a project's earlier meetings into a new analysis.

recall  → history_search (same project, earlier meetings only) → numbered references [P1]…
prompt  → a clearly delimited <past_records> DATA block + rules that past ≠ present
verify  → after the LLM: unknown [P#] removed; past content presented as this meeting's
          decision/task (not grounded in this transcript) removed or flagged
record  → the exact references given to the model are stored with the minutes

The agent never writes to project tables. New decisions/issues/summary become
*proposals* (app.services.memory_service) that the user approves.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from app.agents import review_agent
from app.models import Meeting, Project
from app.schemas.meeting import MinutesUpdate
from app.services import history_search
from app.services.stt_service import Segment

log = logging.getLogger(__name__)

PAST_BLOCK_CHARS = 3500  # whole <past_records> body
ITEM_CHARS = 220  # per quoted past text
MAX_DECISIONS, MAX_PENDING, MAX_ISSUES, MAX_EVIDENCE = 6, 10, 5, 5
REF = re.compile(r"\s*\[P(\d+)\]")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
SOURCE_LABEL = {
    "DECISION": "결정사항",
    "PROJECT_DECISION": "확정 결정",
    "ACTION_ITEM": "업무",
    "OPEN_ISSUE": "미결 사항",
    "PROJECT_ISSUE": "확정 이슈",
    "NEXT_CHECK": "다음 회의 확인",
    "SUMMARY": "요약",
    "DISCUSSION": "논의",
    "TRANSCRIPT": "발언 원문",
    "PROJECT_MEMORY": "프로젝트 메모리",
}
STATUS_LABEL = {"PENDING": "대기", "IN_PROGRESS": "진행 중", "DELAYED": "지연", "ON_HOLD": "보류", "UNKNOWN": "확인 필요"}


def sanitize(text: str, limit: int = ITEM_CHARS) -> str:
    """Past text is quoted as data: no markup that could close the block, one line, bounded."""
    t = _CTRL.sub(" ", text or "")
    t = t.replace("<", "‹").replace(">", "›").replace("```", "'''")
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


@dataclass
class PastContext:
    block: str = ""  # user-prompt section ("" = no history used)
    snapshot: dict | None = None  # stored with the minutes
    refs: dict[str, dict] = field(default_factory=dict)  # "P1" -> reference

    @property
    def used(self) -> bool:
        return bool(self.block)


def _ref_dict(u: history_search.Unit) -> dict:
    return {
        "meeting_id": u.meeting.id,
        "meeting_title": u.meeting.title,
        "meeting_date": u.meeting.meeting_date.isoformat(),
        "source_type": u.source_type,
        "source_record_id": u.source_record_id,
        "relevance_reason": history_search.unit_reason(u),
        "text": u.text,
        "timestamp": u.timestamp,
        "assignee": u.extra.get("assignee"),
        "deadline": u.extra.get("deadline"),
        "status": u.extra.get("status"),
        "evidence": u.extra.get("evidence"),
    }


def _line(ref_id: str, r: dict) -> str:
    head = f"[{ref_id}] {r['meeting_date']} 「{sanitize(r['meeting_title'], 80)}」 · {SOURCE_LABEL.get(r['source_type'], r['source_type'])}"
    if r["source_type"] == "ACTION_ITEM":
        status = STATUS_LABEL.get(r.get("status") or "", r.get("status") or "")
        return f"{head}({status}): {sanitize(r['text'])} — 담당 {sanitize(r.get('assignee') or '미확인', 40)}, 기한 {sanitize(r.get('deadline') or '미확인', 40)}"
    body = f"{head}: {sanitize(r['text'])}"
    if r.get("evidence") and r["source_type"] in ("DECISION", "PROJECT_DECISION"):
        body += f" (당시 발언: \"{sanitize(r['evidence'], 120)}\")"
    if r["source_type"] == "TRANSCRIPT" and r.get("timestamp"):
        body += f" [{r['timestamp']}]"
    return body


def build(db: Session, meeting: Meeting, segments: list[Segment], options: dict | None) -> PastContext:
    """Recall for one analysis. Empty context when the meeting has no project or the user turned it off."""
    options = options or {}
    if not meeting.project_id or not options.get("use_project_history", True):
        return PastContext()
    project = db.get(Project, meeting.project_id)
    if project is None:
        return PastContext()
    r = history_search.search(
        db,
        project.id,
        title=meeting.title,
        agenda=meeting.agenda,
        purpose=meeting.purpose,
        instructions=meeting.instructions,
        keywords=project.keywords,
        transcript_text=" ".join(s.text for s in segments),
        before=meeting.meeting_date,
        before_created=meeting.created_at,
        exclude_meeting_id=meeting.id,
        only_meeting_ids=options.get("history_meeting_ids"),  # None = automatic, [] = none selected
    )
    if not r.searched_meetings:
        return PastContext(snapshot=_snapshot(options, r, []))

    picked: list[history_search.Unit] = []
    seen: set[str] = set()

    same_text: set[tuple[str, str]] = set()  # (meeting, content): a confirmed record and its minutes line are one fact

    def take(units: list[history_search.Unit], n: int) -> None:
        count = 0
        for u in units:
            if count >= n:
                break
            fact = (u.meeting.id, review_agent.norm(u.text))
            if u.source_record_id in seen or fact in same_text:
                continue
            seen.add(u.source_record_id)
            same_text.add(fact)
            picked.append(u)
            count += 1

    # Decisions: user-confirmed ones, or ones from meetings related to this agenda (others are noise).
    # When the user picked the meetings themselves, everything from them counts as relevant.
    chosen_by_user = options.get("history_meeting_ids") is not None
    related_ids = {h.meeting.id for h in r.meetings if h.relevance > 0}
    take([u for u in r.decisions if chosen_by_user or u.source_type == "PROJECT_DECISION" or u.score > 0 or u.meeting.id in related_ids], MAX_DECISIONS)
    if options.get("include_pending_actions", True):
        take(r.pending_actions, MAX_PENDING)
    take(r.issues, MAX_ISSUES)
    take([u for u in r.evidence if u.source_type in ("TRANSCRIPT", "DISCUSSION", "SUMMARY", "NEXT_CHECK", "PROJECT_MEMORY")], MAX_EVIDENCE)

    refs: dict[str, dict] = {}
    lines: list[str] = []
    meetings_line = "관련 이전 회의: " + "; ".join(
        f"{h.meeting.meeting_date.isoformat()} 「{sanitize(h.meeting.title, 80)}」({' · '.join(h.reasons) or '이전 회의'})" for h in r.meetings
    )
    size = len(meetings_line)
    for u in picked:
        ref_id = f"P{len(refs) + 1}"
        rd = _ref_dict(u)
        line = _line(ref_id, rd)
        if size + len(line) + 1 > PAST_BLOCK_CHARS:
            break
        refs[ref_id] = rd
        lines.append(line)
        size += len(line) + 1
    if not refs and not r.meetings:
        return PastContext(snapshot=_snapshot(options, r, []))
    block = "\n".join([meetings_line, *lines])
    log.info("Project memory for meeting %s: %d past meeting(s) searched, %d reference(s), %d chars", meeting.id, r.searched_meetings, len(refs), len(block))
    return PastContext(block=block, snapshot=_snapshot(options, r, [{"ref": k, **v} for k, v in refs.items()]), refs=refs)


def _snapshot(options: dict, r: history_search.HistoryResult, references: list[dict]) -> dict:
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "options": options,
        "query_terms": r.query_terms,
        "searched_meetings": r.searched_meetings,
        "related_meetings": [
            {
                "meeting_id": h.meeting.id,
                "meeting_title": h.meeting.title,
                "meeting_date": h.meeting.meeting_date.isoformat(),
                "relevance_reason": " · ".join(h.reasons) or "이전 회의",
                "open_action_count": h.open_actions,
            }
            for h in r.meetings
        ],
        "references": references,
    }


# ---- verification after the LLM ---------------------------------------------------------


def _similar(a: str, b: str, threshold: float = 0.8) -> bool:
    ca, cb = review_agent.norm(a), review_agent.norm(b)
    if len(ca) < 6 or len(cb) < 6:
        return False
    return ca in cb or cb in ca or SequenceMatcher(None, ca, cb).ratio() >= threshold


def _strip_refs(text: str, known: dict[str, dict], unknown: set[str]) -> str:
    def repl(m: re.Match) -> str:
        if f"P{m.group(1)}" in known:
            return m.group(0)
        unknown.add(f"P{m.group(1)}")
        return ""

    return REF.sub(repl, text)


def verify(minutes: MinutesUpdate, ctx: PastContext, segments: list[Segment]) -> list[str]:
    """Keeps past and present apart. Mutates `minutes`; returns review notes."""
    notes: list[str] = []
    unknown: set[str] = set()
    known = ctx.refs
    # 1) citation markers must point at references the model was actually given
    minutes.meeting_summary = _strip_refs(minutes.meeting_summary, known, unknown)
    for d in minutes.discussion_items:
        d.topic, d.content = _strip_refs(d.topic, known, unknown), _strip_refs(d.content, known, unknown)
    for d in minutes.decisions:
        d.content = _strip_refs(d.content, known, unknown)
    for a in minutes.action_items:
        a.task = _strip_refs(a.task, known, unknown)
    minutes.open_issues = [_strip_refs(x, known, unknown) for x in minutes.open_issues]
    minutes.next_meeting_checks = [_strip_refs(x, known, unknown) for x in minutes.next_meeting_checks]
    if unknown:
        notes.append(f"존재하지 않는 과거 회의 참조 번호를 제거했습니다: {', '.join(sorted(unknown))}")
    if not known:
        return notes

    past = [(k, r["text"]) for k, r in known.items()]

    def past_match(text: str) -> str | None:
        return next((k for k, t in past if _similar(text, t)), None)

    # 2) a decision/task that exists only in the past records was not made in this meeting
    tag = review_agent.NEEDS_REVIEW
    kept_open = []
    for item in minutes.open_issues:
        body = item.removeprefix(tag).strip()
        if item.startswith(tag) and "근거를 찾지 못한 결정사항" in body:
            k = past_match(body.replace("(전사문에서 근거를 찾지 못한 결정사항)", ""))
            if k:
                notes.append(f"이전 회의 [{k}]의 결정이 이번 회의 결정처럼 작성되어 제외했습니다 (이번 회의 전사문에 근거 없음): {body}")
                continue
        kept_open.append(item)
    minutes.open_issues = kept_open
    kept_actions = []
    for a in minutes.action_items:
        if a.task.startswith(tag):
            k = past_match(a.task.removeprefix(tag))
            if k:
                notes.append(f"이전 회의 [{k}]의 업무가 이번 회의에서 언급되지 않아 새 업무로 등록하지 않았습니다: {a.task.removeprefix(tag).strip()}")
                continue
        kept_actions.append(a)
    minutes.action_items = kept_actions
    for d in minutes.decisions:  # grounded in this transcript, yet worded like a past decision → just point it out
        k = past_match(d.content)
        if k:
            notes.append(f"결정사항 '{d.content}'은(는) 이전 회의 [{k}]의 결정과 같습니다. 이번 회의에서 다시 확정한 것인지 원문을 확인하세요.")

    # 3) prose that repeats past content without saying so. A sentence whose content words
    #    are mostly in this meeting's transcript is about this meeting (paraphrase), not the past.
    g = review_agent.Grounding(segments)
    spoken = set(history_search.words(" ".join(s.text for s in segments)))

    def about_this_meeting(sentence: str) -> bool:
        ws = history_search.words(sentence)
        return bool(ws) and sum(w in spoken for w in ws) / len(ws) >= 0.6

    def prose_match(sentence: str) -> str | None:  # whole-sentence similarity, not containment
        c = review_agent.norm(sentence)
        return next((k for k, t in past if len(review_agent.norm(t)) >= 10 and SequenceMatcher(None, c, review_agent.norm(t)).ratio() >= 0.75), None)

    for label, text in [("요약", minutes.meeting_summary), *[(f"논의사항 '{d.topic}'", d.content) for d in minutes.discussion_items]]:
        for sentence in re.split(r"(?<=[.!?。])\s+|\n", text):
            if not sentence.strip() or REF.search(sentence) or "이전 회의" in sentence or "지난 회의" in sentence:
                continue
            k = prose_match(sentence)
            if k and not about_this_meeting(sentence) and not g.locate(sentence, threshold=0.5):
                notes.append(f"{label}의 문장 \"{sentence.strip()}\"은(는) 이전 회의 [{k}] 내용과 같지만 이번 회의 전사문에서 확인되지 않습니다. 과거 내용이 이번 회의 내용처럼 쓰였는지 확인하세요.")
    return notes
