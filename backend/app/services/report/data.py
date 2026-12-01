"""Everything a report is built from: numbered records [S#] for the narrative, plus tables taken
straight from the database (the AI never writes table cells, so statuses, owners and dates are exact).
Records keep their project; a multi-project report keeps every project apart."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionItemHistory, Meeting, MeetingMinutes, Project, Report
from app.schemas.task import TaskOut
from app.services.chat.retrieval import STATUS_KO, Source, _clip
from app.services.knowledge import search as ksearch
from app.services.report import ReportError
from app.services.report.kinds import KINDS
from app.services.task import CLOSED, queries

MAX_SOURCES = 60


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[str]]

    def as_dict(self) -> dict:
        return {"title": self.title, "columns": self.columns, "rows": self.rows}


@dataclass
class ReportData:
    projects: list[Project]
    sources: list[Source] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)  # report header lines (scope, period, assignee)


def scope_projects(db: Session, r: Report) -> list[Project]:
    kind = KINDS[r.kind]
    if kind.scope == "MEETING":
        m = db.get(Meeting, r.meeting_id) if r.meeting_id else None
        if m is None:
            raise ReportError("보고서 대상 회의를 찾을 수 없습니다.", 404)
        return [db.get(Project, m.project_id)] if m.project_id else []
    if r.project_id:
        p = db.get(Project, r.project_id)
        return [p] if p else []
    if kind.scope == "SINGLE":
        raise ReportError(f"{kind.label}는 프로젝트를 하나 선택해야 합니다.", 422)
    ids = r.project_ids or []
    stmt = select(Project).order_by(Project.name)
    stmt = stmt.where(Project.id.in_(ids)) if ids else stmt.where(Project.status != "ARCHIVED")
    return list(db.scalars(stmt))


def _in(d: date | None, start: date | None, end: date | None) -> bool:
    return d is not None and (start is None or d >= start) and (end is None or d <= end)


def _closed_in_period(db: Session, project_id: str, start: date | None, end: date | None) -> dict[str, date]:
    """Task id → date it was closed, from the status history (the date the user/approval closed it)."""
    if start is None and end is None:
        return {}
    lo = datetime.combine(start or date.min, time.min).astimezone()
    hi = datetime.combine(end or date.max, time.max).astimezone()
    rows = db.execute(select(ActionItemHistory.action_item_id, ActionItemHistory.created_at)
                      .where(ActionItemHistory.project_id == project_id, ActionItemHistory.field == "status",
                             ActionItemHistory.new_value.in_(CLOSED), ActionItemHistory.created_at >= lo, ActionItemHistory.created_at <= hi))
    return {tid: at.astimezone().date() for tid, at in rows}


def _task_source(pr: Project, t: TaskOut, closed_on: date | None = None) -> Source:
    bits = [f"상태 {STATUS_KO.get(t.display_status, t.display_status)}" + (" (지연)" if t.is_overdue else ""), f"담당 {t.assignee}"]
    if closed_on:
        bits.append(f"완료 처리일 {closed_on.isoformat()}")
    if t.due_date:
        bits.append(f"마감일 {t.due_date.isoformat()}")
    if t.deadline and t.deadline != "미확인":
        bits.append(f"발언 기한 '{t.deadline}'")
    if t.blocked_reason:
        bits.append(f"보류 사유 {t.blocked_reason}")
    return Source("TASK", pr.id, pr.name, f"업무: {t.task}", _clip(" · ".join(bits) + f" — 출처 회의 {t.meeting_date.isoformat()} '{t.meeting_title}'"),
                  t.meeting_date.isoformat(), {"type": "task", "task_id": t.id, "meeting_id": t.meeting_id})


def _tasks(db: Session, pr: Project, r: Report, today: date) -> tuple[list[tuple[TaskOut, date | None]], list[TaskOut]]:
    """(done in the period with their close date, still open) — assignee filter applied."""
    rows = queries.list_tasks(db, project=pr.id, status="ALL", assignee=r.assignee or None, today=today)
    closed = _closed_in_period(db, pr.id, r.period_start, r.period_end)
    done, open_ = [], []
    for t in rows:
        if t.meeting_date > min(today, r.period_end or today):
            continue  # raised after the report period (or in a meeting that has not happened yet)
        if t.display_status in ("COMPLETED", "CANCELLED"):
            if t.id in closed:
                done.append((t, closed[t.id]))
            elif t.id not in closed and _in(t.meeting_date, r.period_start, r.period_end) and t.display_status == "COMPLETED":
                done.append((t, None))  # already done when the meeting recorded it
        else:
            open_.append(t)
    open_.sort(key=lambda t: (not t.is_overdue, t.due_date or date.max, -t.meeting_date.toordinal()))
    return done, open_


def _task_table(items: list[tuple[Project, TaskOut, date | None]], multi: bool, title: str) -> Table:
    cols = (["프로젝트"] if multi else []) + ["업무", "담당", "상태", "마감일", "출처 회의"]
    rows = []
    for pr, t, closed_on in items:
        status = STATUS_KO.get(t.display_status, t.display_status) + (" (지연)" if t.is_overdue else "") + (f" · {closed_on.isoformat()} 완료" if closed_on else "")
        rows.append(([pr.name] if multi else []) + [t.task, t.assignee, status, t.due_date.isoformat() if t.due_date else (t.deadline or "-"),
                                                     f"{t.meeting_date.isoformat()} {t.meeting_title}"])
    return Table(title, cols, rows)


def _meetings(db: Session, pr: Project, start: date | None, end: date | None, today: date, limit: int = 8) -> list[Meeting]:
    stmt = select(Meeting).where(Meeting.project_id == pr.id, Meeting.meeting_date <= (end or today))
    if start:
        stmt = stmt.where(Meeting.meeting_date >= start)
    return list(db.scalars(stmt.order_by(Meeting.meeting_date.desc()).limit(limit)))


def _meeting_source(db: Session, pr: Project, m: Meeting) -> Source:
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m.id))
    return Source("MEETING", pr.id, pr.name, f"회의: {m.title}", _clip(mn.meeting_summary if mn and mn.meeting_summary else "(회의록 없음)", 400),
                  m.meeting_date.isoformat(), {"type": "meeting", "meeting_id": m.id})


def _decisions(db: Session, pr: Project, start: date | None, end: date | None, limit: int = 10) -> list[Source]:
    out = []
    for d in queries.list_decisions(db, project=pr.id):
        if (start or end) and not _in(d.meeting_date, start, end):
            continue
        text = f"[{ {'ACTIVE': '유효', 'CHANGED': '변경됨', 'CANCELLED': '취소', 'ON_HOLD': '보류', 'RECORDED': '회의록 기록'}.get(d.status, d.status)}] {d.content}"
        if d.previous:
            text += f" (이전 결정: {d.previous})"
        out.append(Source("DECISION", pr.id, pr.name, "결정사항" + (f" — {d.meeting_title}" if d.meeting_title else ""), _clip(text),
                          d.meeting_date.isoformat() if d.meeting_date else None, {"type": "meeting", "meeting_id": d.meeting_id} if d.meeting_id else {}))
        if len(out) >= limit:
            break
    return out


def _issues(db: Session, pr: Project, start: date | None, end: date | None, limit: int = 10) -> list[Source]:
    label = {"CONFIRMED": "확정 이슈", "OPEN_ISSUE": "미결 사항", "NEXT_CHECK": "다음 회의 확인 사항"}
    out = []
    for i in queries.list_issues(db, project=pr.id):
        if i.status in ("RESOLVED", "CLOSED"):
            continue
        if (start or end) and i.kind != "CONFIRMED" and not _in(i.meeting_date, start, end):
            continue  # confirmed issues are open now whatever their date; minutes lines only from the period
        out.append(Source("ISSUE", pr.id, pr.name, label.get(i.kind, "이슈") + (f" — {i.meeting_title}" if i.meeting_title else ""),
                          _clip(i.content + (f" (상태 {i.status}, 심각도 {i.severity})" if i.kind == "CONFIRMED" else "")),
                          i.meeting_date.isoformat() if i.meeting_date else None, {"type": "meeting", "meeting_id": i.meeting_id} if i.meeting_id else {}))
        if len(out) >= limit:
            break
    return out


def _meeting_detail(db: Session, pr: Project | None, m: Meeting) -> tuple[list[Source], list[Table]]:
    pid, pname = (pr.id, pr.name) if pr else ("", "프로젝트 없음")
    link = {"type": "meeting", "meeting_id": m.id}
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m.id))
    if mn is None:
        raise ReportError("이 회의에는 아직 회의록이 없습니다. 회의 분석이 끝난 뒤 만들 수 있습니다.", 409)
    src = [Source("MEETING", pid, pname, f"회의 개요: {m.title}", _clip(f"일시 {m.meeting_date.isoformat()} · 참석 {', '.join(m.attendees or []) or '미확인'}"
                                                                     f" · 목적 {m.purpose or '미확인'} · 요약 {mn.meeting_summary}", 500), m.meeting_date.isoformat(), link)]
    for d in mn.discussion_items or []:
        src.append(Source("MEETING_RECORD", pid, pname, f"논의: {d.get('topic', '')}", _clip(d.get("content", ""), 400), m.meeting_date.isoformat(),
                          link | ({"ts": d["timestamp"]} if d.get("timestamp") else {})))
    for d in mn.decisions or []:
        src.append(Source("DECISION", pid, pname, "결정사항", _clip(d.get("content", "")), m.meeting_date.isoformat(), link))
    for t in queries.list_tasks(db, status="ALL", meeting_id=m.id):
        src.append(_task_source(pr or Project(id="", name="프로젝트 없음"), t))
    for t in mn.open_issues or []:
        src.append(Source("ISSUE", pid, pname, "미결 사항", _clip(t), m.meeting_date.isoformat(), link))
    for t in mn.next_meeting_checks or []:
        src.append(Source("ISSUE", pid, pname, "다음 회의 확인 사항", _clip(t), m.meeting_date.isoformat(), link))
    tasks = queries.list_tasks(db, status="ALL", meeting_id=m.id)
    table = Table("후속 업무", ["업무", "담당", "상태", "기한"], [[t.task, t.assignee, STATUS_KO.get(t.display_status, t.display_status),
                                                               t.due_date.isoformat() if t.due_date else t.deadline] for t in tasks])
    dec = Table("결정사항", ["결정 내용", "발언 시각"], [[d.get("content", ""), d.get("timestamp", "")] for d in mn.decisions or []])
    return src, [t for t in (dec, table) if t.rows]


def gather(db: Session, r: Report, today: date | None = None) -> ReportData:
    today = today or date.today()
    kind = KINDS[r.kind]
    projects = scope_projects(db, r)
    data = ReportData(projects)
    period = f"{r.period_start} ~ {r.period_end}" if r.period_start or r.period_end else "전체 기간"
    data.facts = [f"보고서 종류: {kind.label}", f"대상: {', '.join(p.name for p in projects) or '프로젝트 없음'}", f"기간: {period}", f"작성 기준일: {today.isoformat()}"]
    if r.assignee:
        data.facts.append(f"담당자: {r.assignee}")
    if r.topic:
        data.facts.append(f"검토 주제: {r.topic}")

    if kind.scope == "MEETING":
        m = db.get(Meeting, r.meeting_id)
        data.sources, data.tables = _meeting_detail(db, projects[0] if projects else None, m)
    elif kind.scope == "PERSONAL":  # role-based workspace PHASE 8
        from app.services.report import personal  # noqa: PLC0415

        data.sources, data.tables, data.facts = personal.gather(db, r, projects, today)
    else:
        if not projects:
            raise ReportError("보고서에 포함할 프로젝트가 없습니다.", 422)
        multi = len(projects) > 1
        done_all, open_all = [], []
        cap = max(8, MAX_SOURCES // len(projects))
        from app.services.report import si_data  # noqa: PLC0415  (SI-J; imports this module)

        for pr in projects:
            mine: list[Source] = []
            if kind.si:
                s_src, s_tables, s_facts = si_data.gather(db, r.kind, pr, r.period_start, r.period_end, today)
                mine += s_src
                data.tables += s_tables
                data.facts += s_facts
            if r.kind == "PROJECT":
                bits = [f"상태 {pr.status}"] + ([f"목표 {pr.goal}"] if pr.goal else []) + ([f"고객 {pr.customer_name}"] if pr.customer_name else []) \
                    + ([f"PM {pr.manager}"] if pr.manager else []) + ([f"기간 {pr.start_date or '?'} ~ {pr.end_date or '?'}"] if pr.start_date or pr.end_date else [])
                mine.append(Source("PROJECT", pr.id, pr.name, f"프로젝트: {pr.name} ({pr.project_code})", _clip(" · ".join(bits), 400), None,
                                   {"type": "project", "project_id": pr.id}))
            if r.kind == "TECH":
                hits = ksearch.search(db, pr.id, r.topic or "", date_from=r.period_start, date_to=r.period_end, limit=12)
                for h in hits.documents[:6]:
                    mine.append(Source("DOCUMENT", pr.id, pr.name, f"문서: {h.document.title} ({ksearch.location_label(h.chunk.location)})", _clip(h.chunk.text, 450),
                                       h.document.uploaded_at.date().isoformat(), {"type": "document", "document_id": h.document.id, "chunk_id": h.chunk.id}))
                for h in hits.meetings[:8]:
                    link = {"type": "meeting", "meeting_id": h.unit.meeting.id} | ({"ts": h.unit.timestamp} if h.unit.source_type == "TRANSCRIPT" else {})
                    mine.append(Source("MEETING_RECORD", pr.id, pr.name, f"회의 기록: {h.unit.meeting.title}", _clip(h.unit.text, 450),
                                       h.unit.meeting.meeting_date.isoformat(), link))
                if not mine:
                    raise ReportError(f"'{r.topic}'와 관련된 문서나 회의 기록을 찾지 못했습니다. 기록에 쓰인 단어로 주제를 바꿔 보세요.", 422)
            if r.kind in ("WEEKLY", "MONTHLY", "PROJECT"):
                mine += [_meeting_source(db, pr, m) for m in _meetings(db, pr, r.period_start, r.period_end, today, 6 if r.kind != "PROJECT" else 5)]
            if r.kind in ("WEEKLY", "MONTHLY", "PROJECT", "TASK_RESULT"):
                done, open_ = _tasks(db, pr, r, today)
                mine += [_task_source(pr, t, c) for t, c in done[:12]]
                mine += [_task_source(pr, t) for t in open_[:12]]
                done_all += [(pr, t, c) for t, c in done]
                open_all += [(pr, t, None) for t in open_]
            if r.kind in ("WEEKLY", "MONTHLY", "PROJECT", "TECH"):
                mine += _decisions(db, pr, r.period_start, r.period_end, 8)
            if r.kind in ("WEEKLY", "MONTHLY", "PROJECT"):  # PHASE 8: members' submitted personal reports of this project
                from app.services.report import personal  # noqa: PLC0415

                mine += personal.quotable(db, pr, r.period_start, r.period_end, 6)
            if r.kind in ("WEEKLY", "MONTHLY", "PROJECT", "ISSUE"):
                mine += _issues(db, pr, None if r.kind == "ISSUE" and not r.period_start else r.period_start, r.period_end, 12 if r.kind == "ISSUE" else 6)
            if r.kind == "ISSUE":
                mine += [s for s in _decisions(db, pr, r.period_start, r.period_end, 6)]
            data.sources += mine[:cap]
        if done_all:
            data.tables.append(_task_table(done_all, multi, "완료 업무"))
        if open_all:
            data.tables.append(_task_table(open_all, multi, "진행 중·예정 업무"))
        if r.kind in ("WEEKLY", "MONTHLY", "PROJECT"):  # SI-J: exact SI status tables, only for projects that keep SI records
            for pr in projects:
                data.tables += si_data.status_tables(db, pr, today)
        if r.kind in ("ISSUE", "PROJECT"):
            issues = [s for s in data.sources if s.kind == "ISSUE"]
            if issues:
                data.tables.append(Table("이슈 목록", (["프로젝트"] if multi else []) + ["구분", "내용", "일자"],
                                         [([s.project_name] if multi else []) + [s.title.split(" — ")[0], s.text, s.date or "-"] for s in issues]))
    data.sources = data.sources[:MAX_SOURCES]
    for i, s in enumerate(data.sources, start=1):
        s.ref = f"S{i}"
    return data
