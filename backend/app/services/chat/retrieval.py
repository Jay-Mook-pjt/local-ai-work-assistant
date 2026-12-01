"""Records that can answer a question, numbered [S1], [S2] … — always per project.

Every record comes from the database as it is now (task status = current stored value, decisions
= user-confirmed or the minutes line, never an unapproved AI proposal). Each record keeps its
project and a link to where it came from, so the answer can be checked and opened.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionItem, ActionItemHistory, Meeting, MeetingMinutes, Project
from app.services.chat import understand as u
from app.services.knowledge import search as ksearch
from app.services.task import DISPLAY, queries

TEXT_CHARS = 320
MAX_SOURCES = 40
PER_PROJECT = {u.STATUS: 14, u.TASKS: 15, u.DECISIONS: 10, u.ISSUES: 10, u.CHANGES: 12, u.SEARCH: 8, u.REPORT: 18, u.GENERAL: 4}
STATUS_KO = {"TODO": "대기", "IN_PROGRESS": "진행 중", "BLOCKED": "보류", "COMPLETED": "완료", "CANCELLED": "취소"}
DECISION_KO = {"ACTIVE": "유효", "CHANGED": "변경됨", "CANCELLED": "취소", "ON_HOLD": "보류", "RECORDED": "회의록 기록", "UNKNOWN": "확인 필요"}
FIELD_KO = {"status": "상태", "due_date": "마감일", "start_date": "시작일", "assignee": "담당자", "priority": "우선순위", "blocked_reason": "보류 사유"}


@dataclass
class Source:
    kind: str  # MEETING | TASK | DECISION | ISSUE | CHANGE | DOCUMENT | MEETING_RECORD | PROJECT
    project_id: str
    project_name: str
    title: str
    text: str
    date: str | None = None
    link: dict = field(default_factory=dict)
    ref: str = ""
    rank: int | None = None  # search hits only

    def as_dict(self) -> dict:
        return {"ref": self.ref, "kind": self.kind, "project_id": self.project_id, "project_name": self.project_name, "title": self.title,
                "text": self.text, "date": self.date, "link": self.link}


def _clip(t: str, n: int = TEXT_CHARS) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _in(d: date | None, p: u.Period) -> bool:
    return d is not None and (p.start is None or d >= p.start) and (p.end is None or d <= p.end)


def _meetings(db: Session, pid: str, p: u.Period, limit: int, today: date | None = None) -> list[Meeting]:
    stmt = select(Meeting).where(Meeting.project_id == pid)
    if today is not None and not p.end:  # "최근/지난 회의" never means a meeting scheduled after today
        stmt = stmt.where(Meeting.meeting_date <= today)
    if p.start:
        stmt = stmt.where(Meeting.meeting_date >= p.start)
    if p.end:
        stmt = stmt.where(Meeting.meeting_date <= p.end)
    return list(db.scalars(stmt.order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc()).limit(1 if p.last_meeting else limit)))


def _meeting_sources(db: Session, pr: Project, meetings: list[Meeting]) -> list[Source]:
    out = []
    for m in meetings:
        mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m.id))
        summary = mn.meeting_summary if mn and mn.meeting_summary else "(회의록 없음)"
        out.append(Source("MEETING", pr.id, pr.name, f"회의: {m.title}", _clip(summary), m.meeting_date.isoformat(), {"type": "meeting", "meeting_id": m.id}))
    return out


def _task_sources(db: Session, pr: Project, p: u.Period, *, include_closed: bool, limit: int, today: date) -> list[Source]:
    rows = queries.list_tasks(db, project=pr.id, status="ALL" if include_closed else "OPEN", today=today)
    if p.start or p.end:  # due in the period, or raised in a meeting of the period
        rows = [t for t in rows if _in(t.due_date, p) or _in(t.meeting_date, p) or (t.is_overdue and p.end and p.end >= today)]
    rows.sort(key=lambda t: (not t.is_overdue, t.due_date or date.max, -t.meeting_date.toordinal()))
    out = []
    for t in rows[:limit]:
        bits = [f"상태 {STATUS_KO.get(t.display_status, t.display_status)}" + (" (지연)" if t.is_overdue else ""), f"담당 {t.assignee}"]
        if t.due_date:
            bits.append(f"마감일 {t.due_date.isoformat()}")
        if t.deadline and t.deadline != "미확인":
            bits.append(f"발언 기한 '{t.deadline}'")
        if t.blocked_reason:
            bits.append(f"보류 사유 {t.blocked_reason}")
        out.append(Source("TASK", pr.id, pr.name, f"업무: {t.task}", _clip(" · ".join(bits) + f" — 출처 회의 {t.meeting_date.isoformat()} '{t.meeting_title}'"),
                          t.meeting_date.isoformat(), {"type": "task", "task_id": t.id, "meeting_id": t.meeting_id}))
    return out


def _decision_sources(db: Session, pr: Project, p: u.Period, limit: int, today: date) -> list[Source]:
    rows = queries.list_decisions(db, project=pr.id)
    if p.last_meeting:
        last = _meetings(db, pr.id, u.Period(None, None, "", True), 1, today)
        rows = [r for r in rows if last and r.meeting_id == last[0].id]
    elif p.start or p.end:
        rows = [r for r in rows if _in(r.meeting_date, p)]
    out = []
    for r in rows[:limit]:
        text = f"[{DECISION_KO.get(r.status, r.status)}] {r.content}"
        if r.previous:
            text += f" (이전 결정: {r.previous})"
        if r.replaced_by:
            text += f" (이후 바뀐 결정: {r.replaced_by})"
        when = r.meeting_date.isoformat() if r.meeting_date else None
        out.append(Source("DECISION", pr.id, pr.name, f"결정사항 ({'확정 기록' if r.kind == 'CONFIRMED' else '회의록'})" + (f" — {r.meeting_title}" if r.meeting_title else ""),
                          _clip(text), when, {"type": "meeting", "meeting_id": r.meeting_id} if r.meeting_id else {}))
    return out


def _issue_sources(db: Session, pr: Project, p: u.Period, limit: int, today: date) -> list[Source]:
    rows = [r for r in queries.list_issues(db, project=pr.id) if r.status not in ("RESOLVED", "CLOSED")]
    if p.last_meeting:
        last = _meetings(db, pr.id, u.Period(None, None, "", True), 1, today)
        rows = [r for r in rows if last and r.meeting_id == last[0].id]
    elif p.start or p.end:
        rows = [r for r in rows if _in(r.meeting_date, p)]
    label = {"CONFIRMED": "확정 이슈", "OPEN_ISSUE": "미결 사항", "NEXT_CHECK": "다음 회의 확인 사항"}
    return [Source("ISSUE", pr.id, pr.name, label.get(r.kind, "이슈") + (f" — {r.meeting_title}" if r.meeting_title else ""),
                   _clip(r.content + (f" (상태 {r.status})" if r.kind == "CONFIRMED" else "")), r.meeting_date.isoformat() if r.meeting_date else None,
                   {"type": "meeting", "meeting_id": r.meeting_id} if r.meeting_id else {}) for r in rows[:limit]]


def _change_sources(db: Session, pr: Project, p: u.Period, limit: int, today: date, fields: tuple[str, ...]) -> list[Source]:
    start = p.start or today - timedelta(days=14)
    end = p.end or today
    lo, hi = datetime.combine(start, time.min).astimezone(), datetime.combine(end, time.max).astimezone()  # the user's local days
    rows = db.execute(
        select(ActionItemHistory, ActionItem).join(ActionItem, ActionItem.id == ActionItemHistory.action_item_id)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(Meeting.project_id == pr.id, ActionItemHistory.field.in_(fields), ActionItemHistory.created_at >= lo, ActionItemHistory.created_at <= hi)
        .order_by(ActionItemHistory.created_at.desc()).limit(limit)
    ).all()
    out = []
    for h, a in rows:
        old = _value(h.field, h.old_value)
        new = _value(h.field, h.new_value)
        out.append(Source("CHANGE", pr.id, pr.name, f"변경 이력: {a.task}", _clip(f"{FIELD_KO.get(h.field, h.field)} {old} → {new} (변경자 {h.changed_by})"
                                                                              + (f" 근거: {h.evidence}" if h.evidence else "")),
                          h.created_at.date().isoformat(), {"type": "task", "task_id": a.id, "meeting_id": a.meeting_id}))
    return out


def _value(field_: str, v: str | None) -> str:
    if v in (None, ""):
        return "(없음)"
    if field_ == "status":
        return STATUS_KO.get(DISPLAY.get(v, v), v)
    return v


def _search_sources(db: Session, pr: Project, text_: str, p: u.Period, limit: int) -> list[Source]:
    """Document and meeting hits interleaved by their relative score, so neither kind is always last."""
    if not text_.strip():
        return []
    r = ksearch.search(db, pr.id, text_, date_from=p.start, date_to=p.end, limit=limit)
    ranked: list[tuple[float, Source]] = []
    dbest = max((h.score for h in r.documents), default=1) or 1
    mbest = max((h.score for h in r.meetings), default=1) or 1
    for h in r.documents:
        ranked.append((h.score / dbest, Source("DOCUMENT", pr.id, pr.name, f"문서: {h.document.title} ({ksearch.location_label(h.chunk.location)})",
                                               _clip(h.chunk.text, 420), h.document.uploaded_at.date().isoformat(),
                                               {"type": "document", "document_id": h.document.id, "chunk_id": h.chunk.id})))
    for h in r.meetings:
        link = {"type": "meeting", "meeting_id": h.unit.meeting.id}
        if h.unit.source_type == "TRANSCRIPT":
            link["ts"] = h.unit.timestamp
        label = h.unit.source_type
        ranked.append((h.score / mbest, Source("MEETING_RECORD", pr.id, pr.name, f"회의 기록 ({_SRC_KO.get(label, label)}): {h.unit.meeting.title}",
                                               _clip(h.unit.text, 420), h.unit.meeting.meeting_date.isoformat(), link)))
    ranked.sort(key=lambda x: -x[0])
    out = [src for _, src in ranked[:limit]]
    for i, src in enumerate(out):
        src.rank = i  # position among this project's search hits (0 = most relevant)
    return out


_SRC_KO = {"SUMMARY": "요약", "DISCUSSION": "논의", "DECISION": "결정사항", "ACTION_ITEM": "업무", "OPEN_ISSUE": "미결 사항", "NEXT_CHECK": "다음 확인",
           "TRANSCRIPT": "발언 원문", "PROJECT_DECISION": "확정 결정", "PROJECT_ISSUE": "확정 이슈", "PROJECT_MEMORY": "프로젝트 메모리"}


def _project_source(pr: Project) -> Source:
    bits = [f"상태 {pr.status}"]
    if pr.goal:
        bits.append(f"목표: {pr.goal}")
    if pr.start_date or pr.end_date:
        bits.append(f"기간 {pr.start_date or '?'} ~ {pr.end_date or '?'}")
    if pr.manager:
        bits.append(f"PM {pr.manager}")
    return Source("PROJECT", pr.id, pr.name, f"프로젝트: {pr.name} ({pr.project_code})", _clip(" · ".join(bits)), None, {"type": "project", "project_id": pr.id})


def gather(db: Session, question: str, kinds: list[str], scope: u.Scope, p: u.Period, *, today: date | None = None,
           also: str | None = None) -> list[Source]:
    """Records per project, in project order; numbered globally afterwards. `also` (conversational assistant PHASE 4):
    the subject of the turn before, searched as well for a follow-up — in these projects only."""
    today = today or date.today()
    topic = u.topic(question, scope.projects)
    extra = u.topic_words(question, scope.projects)  # e.g. "반올림 관련 결정사항" → also search "반올림"
    if also:
        topic = f"{also} {topic}".strip()
        extra = list(dict.fromkeys([*also.split(), *extra]))
    asks_closed = "완료된" in question or "끝난" in question or "완료한" in question
    sources: list[Source] = []
    cap = max(4, MAX_SOURCES // max(1, len(scope.projects)))  # every project in scope gets its share
    for pr in scope.projects:
        mine: list[Source] = []
        for kind in kinds:
            n = PER_PROJECT.get(kind, 8)
            if kind == u.STATUS:
                mine.append(_project_source(pr))
                mine += _meeting_sources(db, pr, _meetings(db, pr.id, p, 3, today))
                mine += _task_sources(db, pr, u.Period(None, None, ""), include_closed=False, limit=6, today=today)
                mine += _decision_sources(db, pr, u.Period(None, None, ""), 3, today)
                mine += _issue_sources(db, pr, u.Period(None, None, ""), 3, today)
                mine += _change_sources(db, pr, u.Period(today - timedelta(days=14), today, ""), 3, today, ("status", "due_date"))
            elif kind == u.TASKS:
                mine += _task_sources(db, pr, p, include_closed=asks_closed, limit=n, today=today)
            elif kind == u.DECISIONS:
                mine += _decision_sources(db, pr, p, n, today)
            elif kind == u.ISSUES:
                mine += _issue_sources(db, pr, p, n, today)
            elif kind == u.CHANGES:
                mine += _change_sources(db, pr, p, n, today, ("due_date", "start_date"))
                mine += [s for s in _decision_sources(db, pr, p, n, today) if "변경됨" in s.text or "이전 결정" in s.text]
            elif kind == u.REPORT:
                rp = p if p.start else u.Period(today - timedelta(days=today.weekday()), today, "이번 주")
                mine += _meeting_sources(db, pr, _meetings(db, pr.id, rp, 5, today))
                mine += _change_sources(db, pr, rp, 6, today, ("status",))
                mine += _task_sources(db, pr, u.Period(None, None, ""), include_closed=False, limit=6, today=today)
                mine += _issue_sources(db, pr, rp, 3, today)
            elif kind in (u.SEARCH, u.GENERAL):
                mine += _search_sources(db, pr, topic, p, n)
        if extra and not set(kinds) & {u.SEARCH, u.GENERAL, u.REPORT, u.STATUS}:
            mine += _search_sources(db, pr, " ".join(extra), p, 4)
        seen, uniq = set(), []
        for s in mine:  # the same record reached by two intents is listed once
            key = (s.kind, s.title, s.text)
            if key not in seen:
                seen.add(key)
                uniq.append(s)
        sources += uniq[:cap]
    sources = sources[:MAX_SOURCES]
    for i, s in enumerate(sources, start=1):
        s.ref = f"S{i}"
    return sources
