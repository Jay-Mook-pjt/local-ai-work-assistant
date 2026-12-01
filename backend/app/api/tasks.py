"""Tasks / Decisions / Issues across projects (PHASE E)."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.intelligence import tracking
from app.schemas.task import DecisionRow, IssueRow, TaskHistoryOut, TaskOut, TaskTimelineOut, TaskUpdate
from app.services.task import accounts, queries

router = APIRouter(prefix="/api", tags=["tasks"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
ProjectFilter = Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")]


def _err(exc: queries.TaskError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _vis(db, request: Request) -> access.Visible:
    return access.Visible(db, current_user(request))


def _is_assignee(db, user, task) -> bool:
    """The task's own assignee: the linked account, or (not linked) the name from the minutes matching the user —
    role-based workspace PHASE 4 (services/task/accounts.py). Name equal to the user's own names also counts, as before."""
    return accounts.is_assignee(task, user)


def _task(db, request: Request, task_id: str, perm: str = "project.view"):
    """SI-K: a task follows its meeting (project permission, or the meeting's registrant when it has no project).
    Changing it: task.edit in the project, or the task's own assignee."""
    try:
        a, m = queries.get_task(db, task_id)
    except queries.TaskError as exc:
        raise _err(exc) from exc
    user = current_user(request)
    if perm == "task.edit" and _is_assignee(db, user, a) and access.can_on(db, user, "project.view", m.project_id, m.created_by):
        return a, m
    access.require_on(db, request, perm, m.project_id, m.created_by, not_found="업무를 찾을 수 없습니다.", target=("action_item", a.id))
    return a, m


@router.get("/tasks", response_model=list[TaskOut])
@access.policy("login")
def list_tasks(
    db: DB,
    request: Request,
    project: ProjectFilter = None,
    status: Annotated[Literal["OPEN", "ALL", "TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"], Query()] = "OPEN",
    assignee: Annotated[str | None, Query(max_length=200)] = None,
    due_from: date | None = None,
    due_to: date | None = None,
    overdue: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
    meeting_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
) -> list[TaskOut]:
    return queries.list_tasks(db, project=project, status=status, assignee=assignee, due_from=due_from, due_to=due_to, overdue=overdue, q=q, meeting_id=meeting_id,
                              visible=_vis(db, request))


@router.get("/tasks/assignees", response_model=list[str])
@access.policy("login")
def task_assignees(db: DB, request: Request, project: ProjectFilter = None) -> list[str]:
    return queries.assignees(db, project, visible=_vis(db, request))


@router.patch("/tasks/{task_id}", response_model=TaskOut)
@access.policy("task.edit")
def update_task(task_id: Id, body: TaskUpdate, db: DB, request: Request) -> TaskOut:
    """User change (status / assignee / dates / priority). Every change is kept in the task's history."""
    a, m = _task(db, request, task_id, "task.edit")
    if body.assignee_user_id is not None or "assignee_user_id" in body.clear:
        # linking the account decides whose work it is: the PM / PL (task.edit), not the assignee themself
        access.require_on(db, request, "task.edit", m.project_id, m.created_by, not_found="업무를 찾을 수 없습니다.", target=("action_item", a.id))
    try:
        out, changed = queries.update_task(db, task_id, body, by=actor(request))
    except queries.TaskError as exc:
        raise _err(exc) from exc
    if changed:
        audit_request(db, request, "STATUS_CHANGE" if "status" in changed else "TASK_UPDATE", target_type="action_item", target_id=task_id,
                      project_id=out.project.id if out.project else None, detail={"changed": changed, "body": body.model_dump(mode="json", exclude_none=True)})
    return out


@router.get("/tasks/{task_id}/history", response_model=list[TaskHistoryOut])
@access.policy("project.view")
def task_history(task_id: Id, db: DB, request: Request) -> list[TaskHistoryOut]:
    _task(db, request, task_id)
    try:
        return [TaskHistoryOut.model_validate(h) for h in queries.history(db, task_id)]
    except queries.TaskError as exc:
        raise _err(exc) from exc


@router.get("/tasks/{task_id}/timeline", response_model=TaskTimelineOut)
@access.policy("project.view")
def task_timeline(task_id: Id, db: DB, request: Request) -> TaskTimelineOut:
    """The same work across meetings: linked tasks, where it was talked about, every change, related findings."""
    _task(db, request, task_id)
    try:
        return TaskTimelineOut.model_validate(tracking.timeline(db, task_id))
    except tracking.TrackingError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/decisions", response_model=list[DecisionRow])
@access.policy("login")
def list_decisions(
    db: DB,
    request: Request,
    project: ProjectFilter = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    kind: Literal["ALL", "CONFIRMED", "RECORDED"] = "ALL",
    status: Literal["ACTIVE", "CHANGED", "CANCELLED", "ON_HOLD"] | None = None,
) -> list[DecisionRow]:
    return queries.list_decisions(db, project=project, q=q, date_from=date_from, date_to=date_to, kind=kind, status=status, visible=_vis(db, request))


@router.get("/issues", response_model=list[IssueRow])
@access.policy("login")
def list_issues(
    db: DB,
    request: Request,
    project: ProjectFilter = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    kind: Literal["ALL", "CONFIRMED", "OPEN_ISSUE", "NEXT_CHECK"] = "ALL",
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "ON_HOLD", "UNKNOWN"] | None = None,
) -> list[IssueRow]:
    return queries.list_issues(db, project=project, q=q, date_from=date_from, date_to=date_to, kind=kind, status=status, visible=_vis(db, request))
