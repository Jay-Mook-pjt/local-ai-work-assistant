"""Tasks / Decisions / Issues across projects (PHASE E)."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request

from app.api.deps import DB
from app.core.security import actor, audit_request
from app.intelligence import tracking
from app.schemas.task import DecisionRow, IssueRow, TaskHistoryOut, TaskOut, TaskTimelineOut, TaskUpdate
from app.services.task import queries

router = APIRouter(prefix="/api", tags=["tasks"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
ProjectFilter = Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")]


def _err(exc: queries.TaskError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(
    db: DB,
    project: ProjectFilter = None,
    status: Annotated[Literal["OPEN", "ALL", "TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"], Query()] = "OPEN",
    assignee: Annotated[str | None, Query(max_length=200)] = None,
    due_from: date | None = None,
    due_to: date | None = None,
    overdue: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
    meeting_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
) -> list[TaskOut]:
    return queries.list_tasks(db, project=project, status=status, assignee=assignee, due_from=due_from, due_to=due_to, overdue=overdue, q=q, meeting_id=meeting_id)


@router.get("/tasks/assignees", response_model=list[str])
def task_assignees(db: DB, project: ProjectFilter = None) -> list[str]:
    return queries.assignees(db, project)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: Id, body: TaskUpdate, db: DB, request: Request) -> TaskOut:
    """User change (status / assignee / dates / priority). Every change is kept in the task's history."""
    try:
        out, changed = queries.update_task(db, task_id, body, by=actor(request))
    except queries.TaskError as exc:
        raise _err(exc) from exc
    if changed:
        audit_request(db, request, "STATUS_CHANGE" if "status" in changed else "TASK_UPDATE", target_type="action_item", target_id=task_id,
                      project_id=out.project.id if out.project else None, detail={"changed": changed, "body": body.model_dump(mode="json", exclude_none=True)})
    return out


@router.get("/tasks/{task_id}/history", response_model=list[TaskHistoryOut])
def task_history(task_id: Id, db: DB) -> list[TaskHistoryOut]:
    try:
        return [TaskHistoryOut.model_validate(h) for h in queries.history(db, task_id)]
    except queries.TaskError as exc:
        raise _err(exc) from exc


@router.get("/tasks/{task_id}/timeline", response_model=TaskTimelineOut)
def task_timeline(task_id: Id, db: DB) -> TaskTimelineOut:
    """The same work across meetings: linked tasks, where it was talked about, every change, related findings."""
    try:
        return TaskTimelineOut.model_validate(tracking.timeline(db, task_id))
    except tracking.TrackingError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/decisions", response_model=list[DecisionRow])
def list_decisions(
    db: DB,
    project: ProjectFilter = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    kind: Literal["ALL", "CONFIRMED", "RECORDED"] = "ALL",
    status: Literal["ACTIVE", "CHANGED", "CANCELLED", "ON_HOLD"] | None = None,
) -> list[DecisionRow]:
    return queries.list_decisions(db, project=project, q=q, date_from=date_from, date_to=date_to, kind=kind, status=status)


@router.get("/issues", response_model=list[IssueRow])
def list_issues(
    db: DB,
    project: ProjectFilter = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    kind: Literal["ALL", "CONFIRMED", "OPEN_ISSUE", "NEXT_CHECK"] = "ALL",
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "ON_HOLD", "UNKNOWN"] | None = None,
) -> list[IssueRow]:
    return queries.list_issues(db, project=project, q=q, date_from=date_from, date_to=date_to, kind=kind, status=status)
