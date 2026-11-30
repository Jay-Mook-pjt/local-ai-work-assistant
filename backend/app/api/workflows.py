"""Workflow API (PHASE J): definitions, run, executions with step history, approve / reject / skip, retry, cancel."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import Job, JobStep, Meeting, Project, Report, WorkflowExecution, WorkflowStepRun
from app.workflows import WorkflowError, definitions  # noqa: F401 - registers the built-in workflows
from app.workflows import engine

router = APIRouter(prefix="/api", tags=["workflows"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
StepName = Annotated[str, Path(pattern=r"^[a-z_]{1,50}$")]


def _err(exc: WorkflowError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


class StepDef(BaseModel):
    name: str
    label: str
    kind: str
    guide: str
    skippable: bool


class DefinitionOut(BaseModel):
    name: str
    label: str
    description: str
    target: str
    steps: list[StepDef]


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    period_start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


class SubStep(BaseModel):
    name: str
    status: str
    error: str | None


class StepOut(BaseModel):
    name: str
    label: str
    kind: str
    status: str
    attempt: int
    message: str | None
    error: str | None
    guide: str
    link: str | None
    skippable: bool
    decided_by: str | None
    decision_note: str | None
    started_at: datetime | None
    finished_at: datetime | None
    substeps: list[SubStep] = []  # the meeting pipeline's own steps (analyze)


class ExecutionOut(BaseModel):
    id: str
    workflow: str
    label: str
    status: str
    current_step: str | None
    current_label: str | None
    target_type: str | None
    target_id: str | None
    target_title: str | None
    project_id: str | None
    project_name: str | None
    params: dict[str, Any]
    context: dict[str, Any]
    error: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class ExecutionDetail(ExecutionOut):
    steps: list[StepOut]


def _target_title(db: DB, ex: WorkflowExecution) -> str | None:
    if ex.target_type == "meeting" and ex.target_id:
        m = db.get(Meeting, ex.target_id)
        return f"{m.meeting_date.isoformat()} {m.title}" if m else "(삭제된 회의)"
    if ex.target_type == "project" and ex.target_id:
        p = db.get(Project, ex.target_id)
        period = f" ({ex.params.get('period_start')} ~ {ex.params.get('period_end')})" if ex.params.get("period_start") else ""
        return (p.name if p else "(삭제된 프로젝트)") + period
    return None


def _out(db: DB, ex: WorkflowExecution, model=ExecutionOut):
    d = engine.REGISTRY.get(ex.workflow)
    cur = next((s for s in d.steps if s.name == ex.current_step), None) if d else None
    p = db.get(Project, ex.project_id) if ex.project_id else None
    return model(id=ex.id, workflow=ex.workflow, label=d.label if d else ex.workflow, status=ex.status, current_step=ex.current_step,
                 current_label=cur.label if cur else None, target_type=ex.target_type, target_id=ex.target_id, target_title=_target_title(db, ex),
                 project_id=ex.project_id, project_name=p.name if p else None, params=ex.params or {}, context=ex.context or {}, error=ex.error,
                 created_by=ex.created_by, created_at=ex.created_at, updated_at=ex.updated_at, finished_at=ex.finished_at,
                 **({"steps": _steps(db, ex)} if model is ExecutionDetail else {}))


def _steps(db: DB, ex: WorkflowExecution) -> list[StepOut]:
    d = engine.REGISTRY.get(ex.workflow)
    out = []
    for run in engine.runs(db, ex):
        s = next((x for x in d.steps if x.name == run.step), None) if d else None
        sub = []
        if run.step == "analyze" and ex.target_id:
            job = db.scalar(select(Job).where(Job.meeting_id == ex.target_id).order_by(Job.created_at.desc()).limit(1))
            if job is not None:
                sub = [SubStep(name=j.name, status=j.status, error=j.error) for j in db.scalars(select(JobStep).where(JobStep.job_id == job.id).order_by(JobStep.started_at))]
        link = s.link(ex) if s and s.link else None
        out.append(StepOut(name=run.step, label=s.label if s else run.step, kind=s.kind if s else "?", status=run.status, attempt=run.attempt, message=run.message,
                           error=run.error, guide=s.guide if s else "", link=link, skippable=bool(s and s.skippable), decided_by=run.decided_by,
                           decision_note=run.decision_note, started_at=run.started_at, finished_at=run.finished_at, substeps=sub))
    return out


NOT_FOUND = "워크플로 실행을 찾을 수 없습니다."


def _load(db: DB, ex_id: str, request: Request, perm: str = "project.view") -> WorkflowExecution:
    """SI-K: a run of a project → the permission there; a run without a project → whoever started it (and ADMIN)."""
    ex = db.get(WorkflowExecution, ex_id)
    if ex is None:
        raise HTTPException(404, NOT_FOUND)
    access.require_on(db, request, perm, ex.project_id, ex.created_by, not_found=NOT_FOUND, target=("workflow", ex.id))
    return ex


@router.get("/workflows", response_model=list[DefinitionOut])
@access.policy("login")
def list_definitions() -> list[DefinitionOut]:
    return [DefinitionOut(name=d.name, label=d.label, description=d.description, target=d.target,
                          steps=[StepDef(name=s.name, label=s.label, kind=s.kind, guide=s.guide, skippable=s.skippable) for s in d.steps])
            for d in engine.REGISTRY.values()]


@router.post("/workflows/{name}/run", response_model=ExecutionDetail, status_code=status.HTTP_201_CREATED)
@access.policy("workflow.run")
def run(name: Annotated[str, Path(pattern=r"^[a-z_]{1,50}$")], body: RunIn, db: DB, request: Request) -> ExecutionDetail:
    if body.meeting_id and (m := db.get(Meeting, body.meeting_id)) is not None:
        access.require_on(db, request, "workflow.run", m.project_id, m.created_by, not_found="회의를 찾을 수 없습니다.", target=("meeting", m.id))
    if body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "workflow.run", body.project_id)
    try:
        ex = engine.start(db, name, body.model_dump(exclude_none=True), actor(request))
    except WorkflowError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WORKFLOW_START", target_type="workflow", target_id=ex.id, project_id=ex.project_id, detail={"workflow": name, "params": ex.params})
    return _out(db, ex, ExecutionDetail)


@router.get("/workflow-executions", response_model=list[ExecutionOut])
@access.policy("login")
def list_executions(db: DB, request: Request, status_: Annotated[str | None, Query(alias="status", pattern=r"^(ACTIVE|RUNNING|WAITING|COMPLETED|FAILED|REJECTED|CANCELLED)$")] = None,
                    project: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> list[ExecutionOut]:
    stmt = select(WorkflowExecution).order_by(WorkflowExecution.created_at.desc()).limit(300)
    if status_ == "ACTIVE":
        stmt = stmt.where(WorkflowExecution.status.in_(engine.ACTIVE))
    elif status_:
        stmt = stmt.where(WorkflowExecution.status == status_)
    if project:
        stmt = stmt.where(WorkflowExecution.project_id == project)
    stmt = access.where(stmt, access.Visible(db, current_user(request)).owned_clause(WorkflowExecution.project_id, WorkflowExecution.created_by))
    return [_out(db, ex) for ex in db.scalars(stmt)]


class PendingOut(BaseModel):
    execution_id: str
    workflow_label: str
    target_title: str | None
    step: StepOut


@router.get("/workflow-approvals", response_model=list[PendingOut])
@access.policy("login")
def pending(db: DB, request: Request) -> list[PendingOut]:
    """Every step that waits for a person: approvals and actions in other screens (of the runs the user may see)."""
    out = []
    stmt = (select(WorkflowStepRun, WorkflowExecution).join(WorkflowExecution, WorkflowExecution.id == WorkflowStepRun.execution_id)
            .where(WorkflowExecution.status == "WAITING", WorkflowStepRun.status == "WAITING"))
    stmt = access.where(stmt, access.Visible(db, current_user(request)).owned_clause(WorkflowExecution.project_id, WorkflowExecution.created_by))
    rows = db.execute(stmt.order_by(WorkflowExecution.created_at)).all()
    for run_, ex in rows:
        step = next(s for s in _steps(db, ex) if s.name == run_.step)
        if step.kind in ("APPROVAL", "USER"):
            d = engine.REGISTRY.get(ex.workflow)
            out.append(PendingOut(execution_id=ex.id, workflow_label=d.label if d else ex.workflow, target_title=_target_title(db, ex), step=step))
    return out


@router.get("/workflow-executions/{ex_id}", response_model=ExecutionDetail)
@access.policy("project.view")
def detail(ex_id: Id, db: DB, request: Request) -> ExecutionDetail:
    return _out(db, _load(db, ex_id, request), ExecutionDetail)


def _act(db: DB, request: Request, ex_id: str, action: str, fn) -> ExecutionDetail:
    ex = _load(db, ex_id, request, "workflow.run")
    try:
        fn(ex)
    except WorkflowError as exc:
        db.rollback()
        raise _err(exc) from exc
    db.refresh(ex)
    report = db.get(Report, ex.context["report_id"]) if (ex.context or {}).get("report_id") else None
    audit_request(db, request, action, target_type="workflow", target_id=ex.id, project_id=ex.project_id,
                  detail={"workflow": ex.workflow, "status": ex.status, "report_status": report.status if report else None})
    return _out(db, ex, ExecutionDetail)


@router.post("/workflow-executions/{ex_id}/steps/{step}/approve", response_model=ExecutionDetail)
@access.policy("workflow.run")
def approve(ex_id: Id, step: StepName, body: DecisionIn, db: DB, request: Request) -> ExecutionDetail:
    return _act(db, request, ex_id, "APPROVE", lambda ex: engine.approve(db, ex, step, actor(request), body.note))


@router.post("/workflow-executions/{ex_id}/steps/{step}/reject", response_model=ExecutionDetail)
@access.policy("workflow.run")
def reject(ex_id: Id, step: StepName, body: DecisionIn, db: DB, request: Request) -> ExecutionDetail:
    return _act(db, request, ex_id, "REJECT", lambda ex: engine.reject(db, ex, step, actor(request), body.note))


@router.post("/workflow-executions/{ex_id}/steps/{step}/skip", response_model=ExecutionDetail)
@access.policy("workflow.run")
def skip(ex_id: Id, step: StepName, body: DecisionIn, db: DB, request: Request) -> ExecutionDetail:
    return _act(db, request, ex_id, "WORKFLOW_SKIP", lambda ex: engine.skip(db, ex, step, actor(request), body.note))


@router.post("/workflow-executions/{ex_id}/retry", response_model=ExecutionDetail)
@access.policy("workflow.run")
def retry(ex_id: Id, db: DB, request: Request) -> ExecutionDetail:
    return _act(db, request, ex_id, "WORKFLOW_RETRY", lambda ex: engine.retry(db, ex))


@router.post("/workflow-executions/{ex_id}/refresh", response_model=ExecutionDetail)
@access.policy("project.view")
def refresh(ex_id: Id, db: DB, request: Request) -> ExecutionDetail:
    """Re-checks a waiting step now (the worker also does this between jobs)."""
    ex = _load(db, ex_id, request)
    engine.advance(db, ex.id)
    db.refresh(ex)
    return _out(db, ex, ExecutionDetail)


@router.post("/workflow-executions/{ex_id}/cancel", response_model=ExecutionDetail)
@access.policy("workflow.run")
def cancel(ex_id: Id, db: DB, request: Request) -> ExecutionDetail:
    return _act(db, request, ex_id, "WORKFLOW_CANCEL", lambda ex: engine.cancel(db, ex))
