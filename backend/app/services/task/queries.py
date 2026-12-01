"""Cross-project lists for the Tasks / Decisions / Issues screens (PHASE E).

Project scope: a project filter only ever returns rows whose meeting belongs to that project
(`meetings.project_id`); "none" = meetings without a project."""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.agents.continuity_agent import _same_task
from app.models import ActionItem, ActionItemHistory, Meeting, MeetingMinutes, Project, ProjectDecision, ProjectIssue
from app.schemas.task import DecisionRow, DuplicateRef, IssueRow, ProjectBrief, TaskOut, TaskUpdate
from app.services import task as T
from app.services.meeting_service import _like


class TaskError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _brief(p: Project | None) -> ProjectBrief | None:
    return ProjectBrief(id=p.id, name=p.name, project_code=p.project_code) if p else None


def _scope(stmt, project: str | None, visible=None):
    """`visible` (access.Visible, SI-K): a task / minutes line follows its meeting's visibility."""
    if visible is not None and (c := visible.meeting_clause()) is not None:
        stmt = stmt.where(c)
    if project == "none":
        return stmt.where(Meeting.project_id.is_(None))
    if project:
        return stmt.where(Meeting.project_id == project)
    return stmt


def _links(db: Session, tasks: list[ActionItem]) -> dict[str, tuple[str | None, str | None, str | None]]:
    """task id → (user id, ACCOUNT | NAME, account display name) — services/task/accounts.py."""
    from app.models import User  # noqa: PLC0415
    from app.services.task import accounts  # noqa: PLC0415

    res = accounts.resolve(db, tasks)
    ids = {u for u, _ in res.values() if u}
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return {k: (u, how, names.get(u or "")) for k, (u, how) in res.items()}


def _out(a: ActionItem, m: Meeting, today: date, dups: list[DuplicateRef] | None = None, link: tuple | None = None) -> TaskOut:
    uid, how, account = link or (None, None, None)
    return TaskOut(
        assignee_user_id=uid, assignee_link=how, assignee_account=account,
        id=a.id, task=a.task, task_description=a.task_description, assignee=a.assignee, deadline=a.deadline, due_date=a.due_date,
        start_date=a.start_date, priority=a.priority, status=a.status, display_status=T.display_status(a.status), is_overdue=T.is_overdue(a, today),
        blocked_reason=a.blocked_reason, evidence=a.evidence, timestamp=a.timestamp, meeting_id=m.id, meeting_title=m.title, meeting_date=m.meeting_date,
        project=_brief(m.project), related_action_item_id=a.related_action_item_id, source_meeting_id=a.source_meeting_id,
        edited_by_user=bool(a.edited_by_user), updated_at=a.updated_at, possible_duplicates=dups or [],
    )


def list_tasks(db: Session, *, project: str | None = None, status: str | None = "OPEN", assignee: str | None = None, due_from: date | None = None,
               due_to: date | None = None, overdue: bool = False, q: str | None = None, meeting_id: str | None = None, limit: int = 500,
               today: date | None = None, visible=None) -> list[TaskOut]:
    today = today or date.today()
    stmt = _scope(select(ActionItem, Meeting).join(Meeting, Meeting.id == ActionItem.meeting_id), project, visible)
    if status == "OPEN":
        stmt = stmt.where(ActionItem.status.not_in(T.CLOSED))
    elif status and status != "ALL":
        stmt = stmt.where(ActionItem.status.in_([k for k, v in T.DISPLAY.items() if v == status]))
    if assignee:
        stmt = stmt.where(ActionItem.assignee == assignee)
    if due_from:
        stmt = stmt.where(ActionItem.due_date >= due_from)
    if due_to:
        stmt = stmt.where(ActionItem.due_date <= due_to)
    if overdue:
        stmt = stmt.where(ActionItem.status.not_in(T.CLOSED), or_(ActionItem.status == "DELAYED", and_(ActionItem.due_date.is_not(None), ActionItem.due_date < today)))
    if q and q.strip():
        pat = _like(q.strip())
        stmt = stmt.where(or_(ActionItem.task.ilike(pat, escape="\\"), ActionItem.assignee.ilike(pat, escape="\\"), Meeting.title.ilike(pat, escape="\\")))
    if meeting_id:
        stmt = stmt.where(ActionItem.meeting_id == meeting_id)
    rows = list(db.execute(stmt.order_by(Meeting.meeting_date.desc(), ActionItem.position).limit(limit)))
    dups = _duplicates(db, [a for a, _ in rows if T.is_open(a.status)])
    links = _links(db, [a for a, _ in rows])
    out = [_out(a, m, today, dups.get(a.id), links.get(a.id)) for a, m in rows]
    from app.intelligence import tracking  # noqa: PLC0415

    marks = tracking.repeat_marks(db, [a for a, _ in rows if T.is_open(a.status)])
    for t in out:
        t.repeated_meetings = marks.get(t.id)
    # overdue first, then by due date (no date last), then newest meeting
    out.sort(key=lambda t: (not t.is_overdue, t.due_date or date.max, -t.meeting_date.toordinal()))
    return out


def _duplicates(db: Session, tasks: list[ActionItem]) -> dict[str, list[DuplicateRef]]:
    """Open tasks of the same project (or both without one) that look like the same work and are
    not already linked to each other (rule 5: '중복 업무 탐지')."""
    if not tasks:
        return {}
    pids = {a.project_id for a in tasks}
    pool = list(db.execute(
        select(ActionItem, Meeting).join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(ActionItem.status.not_in(T.CLOSED), or_(ActionItem.project_id.in_([p for p in pids if p]), ActionItem.project_id.is_(None) if None in pids else False))
    ))
    out: dict[str, list[DuplicateRef]] = {}
    for a in tasks:
        for b, mb in pool:
            if b.id == a.id or b.project_id != a.project_id:
                continue
            if a.related_action_item_id == b.id or b.related_action_item_id == a.id:
                continue  # already known to be the same work (carried over)
            if _same_task(a.task, b.task):
                out.setdefault(a.id, []).append(DuplicateRef(id=b.id, task=b.task, meeting_id=mb.id, meeting_title=mb.title, meeting_date=mb.meeting_date))
    return out


def get_task(db: Session, task_id: str) -> tuple[ActionItem, Meeting]:
    row = db.execute(select(ActionItem, Meeting).join(Meeting, Meeting.id == ActionItem.meeting_id).where(ActionItem.id == task_id)).first()
    if row is None:
        raise TaskError("업무를 찾을 수 없습니다.", 404)
    return row[0], row[1]


def update_task(db: Session, task_id: str, body: TaskUpdate, *, by: str) -> tuple[TaskOut, list[str]]:
    a, m = get_task(db, task_id)
    changes: dict = {}
    if body.status is not None:
        target = T.STORE[body.status]
        # keep the stored value when it already means the chosen status (e.g. DONE stays DONE for "COMPLETED")
        if T.display_status(a.status) != body.status:
            changes["status"] = target
    if body.assignee_user_id is not None:
        from app.services.task import accounts  # noqa: PLC0415

        if not accounts.is_active_member(db, m.project_id, body.assignee_user_id):
            raise TaskError("담당 계정은 이 업무가 속한 프로젝트의 구성원이어야 합니다." if m.project_id else "프로젝트가 없는 업무는 계정을 연결할 수 없습니다.", 422)
    for f in ("assignee", "due_date", "start_date", "priority", "blocked_reason", "assignee_user_id"):
        v = getattr(body, f)
        if v is not None:
            changes[f] = v
    for f in body.clear:
        changes[f] = None
    start = changes.get("start_date", a.start_date)
    due = changes.get("due_date", a.due_date)
    if start and due and due < start:
        raise TaskError("마감일은 시작일보다 빠를 수 없습니다.", 422)
    changed = T.apply_changes(db, a, changes, by=by, source="TASKS_SCREEN")
    if changed:
        a.edited_by_user = True
        mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m.id))
        if mn is not None:
            mn.edited = True  # a later AI re-analysis must not silently replace user-managed tasks
    db.commit()
    db.refresh(a)
    return _out(a, m, date.today(), _duplicates(db, [a] if T.is_open(a.status) else []).get(a.id), _links(db, [a]).get(a.id)), changed


def history(db: Session, task_id: str) -> list[ActionItemHistory]:
    get_task(db, task_id)
    return list(db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id == task_id).order_by(ActionItemHistory.created_at.desc())))


def assignees(db: Session, project: str | None = None, visible=None) -> list[str]:
    stmt = _scope(select(ActionItem.assignee, func.count()).join(Meeting, Meeting.id == ActionItem.meeting_id), project, visible)
    return [a for a, _ in db.execute(stmt.group_by(ActionItem.assignee).order_by(func.count().desc())) if a and a != "미확인"]


# ---- decisions / issues --------------------------------------------------------------------------


def _in_range(d: date | None, frm: date | None, to: date | None) -> bool:
    return d is not None and (not frm or d >= frm) and (not to or d <= to) if (frm or to) else True


def _matches(text: str, q: str | None) -> bool:
    return not q or q.strip().lower() in (text or "").lower()


def list_decisions(db: Session, *, project: str | None = None, q: str | None = None, date_from: date | None = None, date_to: date | None = None,
                   kind: str = "ALL", status: str | None = None, visible=None) -> list[DecisionRow]:
    out: list[DecisionRow] = []
    if kind in ("ALL", "CONFIRMED"):
        stmt = select(ProjectDecision, Meeting).outerjoin(Meeting, Meeting.id == ProjectDecision.meeting_id).where(ProjectDecision.review_status == "CONFIRMED")
        if project == "none":
            stmt = stmt.where(False)  # confirmed decisions always belong to a project
        elif project:
            stmt = stmt.where(ProjectDecision.project_id == project)
        if visible is not None and (c := visible.projects_clause(ProjectDecision.project_id)) is not None:
            stmt = stmt.where(c)
        rows = list(db.execute(stmt))
        by_id = {d.id: d for d, _ in rows}
        replaced = {d.previous_decision_id: d for d, _ in rows if d.previous_decision_id}
        projects = {p.id: p for p in db.scalars(select(Project).where(Project.id.in_({d.project_id for d, _ in rows})))}
        for d, m in rows:
            if status and d.status != status:
                continue
            day = d.decision_date or (m.meeting_date if m else None)
            if not _in_range(day, date_from, date_to) or not _matches(d.decision_content, q):
                continue
            prev = by_id.get(d.previous_decision_id) if d.previous_decision_id else None
            nxt = replaced.get(d.id)
            out.append(DecisionRow(kind="CONFIRMED", id=d.id, content=d.decision_content, status=d.status, evidence=d.evidence, timestamp=d.source_timestamp,
                                   meeting_id=m.id if m else None, meeting_title=m.title if m else None, meeting_date=day, project=_brief(projects.get(d.project_id)),
                                   previous=prev.decision_content if prev else None, replaced_by=nxt.decision_content if nxt else None))
    if kind in ("ALL", "RECORDED") and not status:
        stmt = _scope(select(MeetingMinutes, Meeting).join(Meeting, Meeting.id == MeetingMinutes.meeting_id), project, visible)
        for mn, m in db.execute(stmt):
            if not _in_range(m.meeting_date, date_from, date_to):
                continue
            for i, d in enumerate(mn.decisions or []):
                if d.get("content") and _matches(d["content"], q):
                    out.append(DecisionRow(kind="RECORDED", id=f"minutes:{mn.id}:decision:{i}", content=d["content"], status="RECORDED", evidence=d.get("evidence", ""),
                                           timestamp=d.get("timestamp", "미확인"), meeting_id=m.id, meeting_title=m.title, meeting_date=m.meeting_date, project=_brief(m.project)))
    _attach_certainty(db, out)
    out.sort(key=lambda r: (r.meeting_date or date.min), reverse=True)
    return out


def _attach_certainty(db: Session, rows: list[DecisionRow]) -> None:
    """PI-5: certainty and thread of each row, from the decision-thread index (matched by meeting + sentence)."""
    from app.models import DecisionThread, DecisionThreadItem  # noqa: PLC0415

    mids = {r.meeting_id for r in rows if r.meeting_id}
    if not mids:
        return
    found = db.execute(select(DecisionThreadItem, DecisionThread).join(DecisionThread, DecisionThread.id == DecisionThreadItem.thread_id)
                       .where(DecisionThreadItem.meeting_id.in_(mids), DecisionThread.active.is_(True))).all()
    index = {(i.meeting_id, i.content.strip()): (i, t) for i, t in found}
    for r in rows:
        hit = index.get((r.meeting_id, r.content.strip()))
        if hit:
            i, t = hit
            r.certainty, r.certainty_by, r.thread_id, r.thread_state = i.certainty, (i.values or {}).get("by", "RULE"), t.id, t.state


def list_issues(db: Session, *, project: str | None = None, q: str | None = None, date_from: date | None = None, date_to: date | None = None,
                kind: str = "ALL", status: str | None = None, visible=None) -> list[IssueRow]:
    out: list[IssueRow] = []
    if kind in ("ALL", "CONFIRMED"):
        stmt = select(ProjectIssue, Meeting).outerjoin(Meeting, Meeting.id == ProjectIssue.meeting_id).where(ProjectIssue.review_status == "CONFIRMED")
        if project == "none":
            stmt = stmt.where(False)
        elif project:
            stmt = stmt.where(ProjectIssue.project_id == project)
        if visible is not None and (c := visible.projects_clause(ProjectIssue.project_id)) is not None:
            stmt = stmt.where(c)
        rows = list(db.execute(stmt))
        projects = {p.id: p for p in db.scalars(select(Project).where(Project.id.in_({i.project_id for i, _ in rows})))}
        for i, m in rows:
            if (status and i.status != status) or not _in_range(m.meeting_date if m else None, date_from, date_to) or not _matches(f"{i.issue_title} {i.issue_description}", q):
                continue
            out.append(IssueRow(kind="CONFIRMED", id=i.id, content=i.issue_title, status=i.status, severity=i.severity, meeting_id=m.id if m else None,
                                meeting_title=m.title if m else None, meeting_date=m.meeting_date if m else None, project=_brief(projects.get(i.project_id))))
    if kind in ("ALL", "OPEN_ISSUE", "NEXT_CHECK") and not status:
        stmt = _scope(select(MeetingMinutes, Meeting).join(Meeting, Meeting.id == MeetingMinutes.meeting_id), project, visible)
        for mn, m in db.execute(stmt):
            if not _in_range(m.meeting_date, date_from, date_to):
                continue
            for k, items in (("OPEN_ISSUE", mn.open_issues or []), ("NEXT_CHECK", mn.next_meeting_checks or [])):
                if kind not in ("ALL", k):
                    continue
                for j, t in enumerate(items):
                    if t and _matches(t, q):
                        out.append(IssueRow(kind=k, id=f"minutes:{mn.id}:{k.lower()}:{j}", content=t, status="RECORDED", meeting_id=m.id, meeting_title=m.title,
                                            meeting_date=m.meeting_date, project=_brief(m.project)))
    out.sort(key=lambda r: (r.meeting_date or date.min), reverse=True)
    return out
