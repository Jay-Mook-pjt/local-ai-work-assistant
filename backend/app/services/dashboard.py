"""Dashboard overview (PHASE K, MODULE 01). Every number is a plain count of what the other screens
show (same task status mapping, same overdue rule), so a figure here can always be found there.

Week = Monday–Sunday of today's local date. Projects in ARCHIVED status are left out of per-project
progress but still counted in the total.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ActionItemHistory, Meeting, Project, Report, WorkflowExecution, WorkflowStepRun
from app.services.report.kinds import KINDS as REPORT_KINDS
from app.services.task import CLOSED, queries

PROJECT_STATUSES = ("PLANNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED", "ARCHIVED")


class ProjectCounts(BaseModel):
    total: int
    in_progress: int
    by_status: dict[str, int]


class MeetingBrief(BaseModel):
    id: str
    title: str
    meeting_date: date
    status: str
    project_id: str | None
    project_name: str | None


class TaskBrief(BaseModel):
    id: str
    task: str
    assignee: str
    display_status: str
    due_date: date | None
    deadline: str
    is_overdue: bool
    meeting_id: str
    meeting_title: str
    project_name: str | None


class WeekSummary(BaseModel):
    start: date
    end: date
    meetings: int
    tasks_raised: int  # action items from this week's meetings
    tasks_completed: int  # status changed to done/completed this week (history)
    tasks_due: int  # open tasks with a due date this week
    decisions: int  # decisions from this week's meetings


class DecisionBrief(BaseModel):
    content: str
    kind: str  # CONFIRMED | RECORDED
    status: str
    meeting_id: str | None
    meeting_title: str | None
    meeting_date: date | None
    project_name: str | None


class IssueBrief(BaseModel):
    content: str
    kind: str
    severity: str | None
    status: str
    meeting_id: str | None
    meeting_title: str | None
    meeting_date: date | None
    project_name: str | None


class ReportBrief(BaseModel):
    id: str
    title: str
    kind_label: str
    status: str
    generation: str
    current_version: int
    updated_at: datetime
    project_name: str | None


class ProjectProgress(BaseModel):
    id: str
    name: str
    project_code: str
    status: str
    tasks_total: int
    tasks_done: int  # completed + cancelled
    tasks_in_progress: int
    tasks_todo: int  # waiting + blocked, not overdue
    tasks_overdue: int
    open_issues: int
    meetings: int
    last_meeting_date: date | None


class Pending(BaseModel):
    workflow_steps: int  # workflow steps waiting for a person
    draft_reports: int  # report drafts ready for review
    failed_workflows: int


class DashboardOverview(BaseModel):
    today: date
    projects: ProjectCounts
    week: WeekSummary
    this_week_meetings: list[MeetingBrief]
    open_tasks: int
    overdue_tasks: int
    overdue: list[TaskBrief]
    recent_decisions: list[DecisionBrief]
    key_issues: list[IssueBrief]
    recent_reports: list[ReportBrief]
    project_progress: list[ProjectProgress]
    pending: Pending


SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def overview(db: Session, today: date | None = None, visible=None) -> DashboardOverview:
    """`visible` (access.Visible, SI-K): only the projects, meetings, tasks, reports and workflows the user may see."""
    today = today or date.today()
    vis_all = visible is None or visible.all

    def pw(stmt, col):  # rows of visible projects
        return stmt if vis_all else stmt.where(col.in_(sorted(visible.projects)))

    def mw(stmt):  # visible meetings
        return stmt if vis_all else stmt.where(visible.meeting_clause())
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    names = dict(db.execute(select(Project.id, Project.name)).all())

    # projects
    by_status = Counter(dict(db.execute(pw(select(Project.status, func.count()), Project.id).group_by(Project.status)).all()))
    projects = ProjectCounts(total=sum(by_status.values()), in_progress=by_status.get("IN_PROGRESS", 0), by_status={s: by_status.get(s, 0) for s in PROJECT_STATUSES})

    # meetings this week (up to today and later this week — a scheduled meeting is shown too)
    week_meetings = list(db.scalars(mw(select(Meeting)).where(Meeting.meeting_date >= monday, Meeting.meeting_date <= sunday)
                                    .order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc())))
    this_week = [MeetingBrief(id=m.id, title=m.title, meeting_date=m.meeting_date, status=m.status, project_id=m.project_id, project_name=names.get(m.project_id))
                 for m in week_meetings[:8]]

    # tasks (all of them once, then counted in Python with the same rules as the Tasks screen)
    tasks = queries.list_tasks(db, status="ALL", today=today, limit=100_000, visible=visible)
    open_ = [t for t in tasks if t.status not in CLOSED]
    overdue = sorted((t for t in open_ if t.is_overdue), key=lambda t: (t.due_date or date.min, t.meeting_date))
    lo, hi = datetime.combine(monday, time.min).astimezone(), datetime.combine(sunday, time.max).astimezone()
    completed_ids = set(db.scalars(select(ActionItemHistory.action_item_id).where(
        ActionItemHistory.field == "status", ActionItemHistory.new_value.in_(("DONE", "COMPLETED")), ActionItemHistory.created_at >= lo,
        ActionItemHistory.created_at <= hi)))
    week_ids = {m.id for m in week_meetings}
    decisions_all = queries.list_decisions(db, visible=visible)
    week = WeekSummary(
        start=monday, end=sunday, meetings=len(week_meetings),
        tasks_raised=sum(1 for t in tasks if t.meeting_id in week_ids),
        tasks_completed=sum(1 for t in tasks if t.id in completed_ids and t.status in ("DONE", "COMPLETED")),
        tasks_due=sum(1 for t in open_ if t.due_date and monday <= t.due_date <= sunday),
        decisions=sum(1 for d in decisions_all if d.kind == "RECORDED" and d.meeting_id in week_ids),
    )

    def brief(t) -> TaskBrief:
        return TaskBrief(id=t.id, task=t.task, assignee=t.assignee, display_status=t.display_status, due_date=t.due_date, deadline=t.deadline,
                         is_overdue=t.is_overdue, meeting_id=t.meeting_id, meeting_title=t.meeting_title, project_name=t.project.name if t.project else None)

    # decisions: confirmed active first, then minutes lines, newest meeting first
    decisions = sorted((d for d in decisions_all if d.status in ("ACTIVE", "RECORDED")),
                       key=lambda d: (d.meeting_date or date.min, d.kind == "CONFIRMED"), reverse=True)[:6]
    # issues: confirmed open issues by severity, then recent minutes open issues
    issues = [i for i in queries.list_issues(db, visible=visible) if i.kind != "NEXT_CHECK" and i.status not in ("RESOLVED", "CLOSED")]
    issues.sort(key=lambda i: (i.kind != "CONFIRMED", SEVERITY_ORDER.get(i.severity or "", 9), -(i.meeting_date or date.min).toordinal()))

    from app.services.report import service as report_service  # noqa: PLC0415

    reports = report_service.listing(db, visible=visible)[:5]

    # per project progress (non-archived)
    progress = []
    meeting_rows = db.execute(mw(select(Meeting.project_id, func.count())).where(Meeting.project_id.is_not(None)).group_by(Meeting.project_id)).all()
    last_rows = db.execute(select(Meeting.project_id, func.max(Meeting.meeting_date)).where(Meeting.project_id.is_not(None), Meeting.meeting_date <= today)
                           .group_by(Meeting.project_id)).all()  # "최근" = latest meeting up to today, not one scheduled later
    last_by_project = dict(last_rows)
    meetings_by_project = {pid: (n, last_by_project.get(pid)) for pid, n in meeting_rows}
    open_issues_by_project = Counter(i.project.id for i in issues if i.project)
    for p in db.scalars(pw(select(Project), Project.id).where(Project.status != "ARCHIVED").order_by(Project.name)):
        mine = [t for t in tasks if t.project and t.project.id == p.id]
        done = sum(1 for t in mine if t.status in CLOSED)
        over = sum(1 for t in mine if t.status not in CLOSED and t.is_overdue)
        prog = sum(1 for t in mine if t.status not in CLOSED and not t.is_overdue and t.display_status == "IN_PROGRESS")
        n, last = meetings_by_project.get(p.id, (0, None))
        progress.append(ProjectProgress(id=p.id, name=p.name, project_code=p.project_code, status=p.status, tasks_total=len(mine), tasks_done=done,
                                        tasks_in_progress=prog, tasks_todo=len(mine) - done - over - prog, tasks_overdue=over,
                                        open_issues=open_issues_by_project.get(p.id, 0), meetings=n, last_meeting_date=last))

    def ww(stmt):  # visible workflow runs
        return stmt if vis_all else stmt.where(visible.owned_clause(WorkflowExecution.project_id, WorkflowExecution.created_by))

    waiting_steps = db.scalar(ww(select(func.count()).select_from(WorkflowStepRun).join(WorkflowExecution, WorkflowExecution.id == WorkflowStepRun.execution_id)
                                 .where(WorkflowExecution.status == "WAITING", WorkflowStepRun.status == "WAITING"))) or 0
    return DashboardOverview(
        today=today, projects=projects, week=week, this_week_meetings=this_week,
        open_tasks=len(open_), overdue_tasks=len(overdue), overdue=[brief(t) for t in overdue[:6]],
        recent_decisions=[DecisionBrief(content=d.content, kind=d.kind, status=d.status, meeting_id=d.meeting_id, meeting_title=d.meeting_title,
                                        meeting_date=d.meeting_date, project_name=d.project.name if d.project else None) for d in decisions],
        key_issues=[IssueBrief(content=i.content, kind=i.kind, severity=i.severity, status=i.status, meeting_id=i.meeting_id, meeting_title=i.meeting_title,
                               meeting_date=i.meeting_date, project_name=i.project.name if i.project else None) for i in issues[:6]],
        recent_reports=[ReportBrief(id=r.id, title=r.title, kind_label=REPORT_KINDS[r.kind].label, status=r.status, generation=r.generation,
                                    current_version=r.current_version, updated_at=r.updated_at, project_name=names.get(r.project_id)) for r in reports],
        project_progress=progress,
        pending=Pending(
            workflow_steps=waiting_steps,
            draft_reports=sum(1 for r in report_service.listing(db, status="DRAFT", visible=visible) if r.generation == "READY" and r.current_version > 0)
            if not vis_all else db.scalar(select(func.count()).select_from(Report).where(Report.status == "DRAFT", Report.generation == "READY",
                                                                                       Report.current_version > 0)) or 0,
            failed_workflows=db.scalar(ww(select(func.count()).select_from(WorkflowExecution).where(WorkflowExecution.status == "FAILED"))) or 0,
        ),
    )
