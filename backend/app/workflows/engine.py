"""Workflow engine: start, advance (one process at a time), approve / reject / skip, retry, cancel.

Advancing is idempotent: finished steps are never re-run; a FAILED execution resumes at its failed
step on retry. The worker calls `tick()` between jobs so WAIT / USER steps notice when the job or the
person's action they wait for is done.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import WorkflowExecution, WorkflowStepRun, utcnow
from app.workflows import WorkflowError

log = logging.getLogger(__name__)
ACTIVE = ("RUNNING", "WAITING")
LEASE = timedelta(seconds=120)


@dataclass
class Result:
    """What a step function returns. status DONE (output merged into the execution context),
    WAITING (message shown), or FAILED (error shown; retry resumes here)."""

    status: str
    message: str | None = None
    output: dict = field(default_factory=dict)

    @staticmethod
    def done(message: str | None = None, **output) -> Result:
        return Result("DONE", message, output)

    @staticmethod
    def waiting(message: str) -> Result:
        return Result("WAITING", message)

    @staticmethod
    def failed(message: str) -> Result:
        return Result("FAILED", message)


@dataclass
class Ctx:
    db: Session
    execution: WorkflowExecution
    step: WorkflowStepRun

    @property
    def data(self) -> dict:
        return self.execution.context

    @property
    def params(self) -> dict:
        return self.execution.params


@dataclass(frozen=True)
class Step:
    name: str
    label: str
    kind: str  # AUTO | WAIT | APPROVAL | USER
    run: Callable[[Ctx], Result] | None = None  # AUTO / WAIT / USER check
    on_approve: Callable[[Ctx, str], None] | None = None  # APPROVAL: the only place a state change happens
    guide: str = ""  # what the person should do (APPROVAL / USER)
    link: Callable[[WorkflowExecution], str | None] | None = None  # screen where to do it
    skippable: bool = False


@dataclass(frozen=True)
class Definition:
    name: str
    label: str
    description: str
    target: str  # meeting | project
    steps: tuple[Step, ...]
    version: int = 1
    start: Callable[[Session, dict], dict] | None = None  # validates params → {project_id, target_id, params}


REGISTRY: dict[str, Definition] = {}


def register(d: Definition) -> None:
    REGISTRY[d.name] = d


def definition(name: str) -> Definition:
    if name not in REGISTRY:
        raise WorkflowError("알 수 없는 워크플로입니다.", 404)
    return REGISTRY[name]


def _step(d: Definition, name: str) -> Step:
    return next(s for s in d.steps if s.name == name)


def runs(db: Session, ex: WorkflowExecution) -> list[WorkflowStepRun]:
    return list(db.scalars(select(WorkflowStepRun).where(WorkflowStepRun.execution_id == ex.id).order_by(WorkflowStepRun.position)))


# ---- lifecycle -------------------------------------------------------------------------------------


def start(db: Session, name: str, params: dict, by: str) -> WorkflowExecution:
    d = definition(name)
    scope = d.start(db, params) if d.start else {"params": params}
    key = f"{name}:{scope.get('target_id') or scope.get('project_id') or ''}:{scope.get('dedupe_suffix', '')}"
    if db.scalar(select(WorkflowExecution.id).where(WorkflowExecution.dedupe_key == key, WorkflowExecution.status.in_(ACTIVE))):
        raise WorkflowError("같은 대상으로 진행 중인 워크플로가 있습니다. 그 실행을 끝내거나 취소한 뒤 다시 시작하세요.", 409)
    ex = WorkflowExecution(workflow=name, version=d.version, project_id=scope.get("project_id"), target_type=d.target, target_id=scope.get("target_id"),
                           params=scope.get("params", {}), context={}, dedupe_key=key, created_by=by, current_step=d.steps[0].name)
    db.add(ex)
    db.flush()
    for i, s in enumerate(d.steps):
        db.add(WorkflowStepRun(execution_id=ex.id, step=s.name, position=i))
    db.commit()
    advance(db, ex.id)
    db.refresh(ex)
    return ex


def _lease(db: Session, ex_id: str) -> bool:
    now = utcnow()
    r = db.execute(update(WorkflowExecution).where(WorkflowExecution.id == ex_id, WorkflowExecution.status.in_(ACTIVE),
                                                   (WorkflowExecution.lease_until.is_(None)) | (WorkflowExecution.lease_until < now))
                   .values(lease_until=now + LEASE).execution_options(synchronize_session=False))
    db.commit()
    return r.rowcount == 1


def _release(db: Session, ex_id: str) -> None:
    db.execute(update(WorkflowExecution).where(WorkflowExecution.id == ex_id).values(lease_until=None).execution_options(synchronize_session=False))
    db.commit()


def advance(db: Session, ex_id: str) -> None:
    """Runs steps until one waits, fails, or the workflow ends. Safe to call from API and worker at once."""
    if not _lease(db, ex_id):
        return
    try:
        ex = db.get(WorkflowExecution, ex_id)
        db.refresh(ex)
        d = definition(ex.workflow)
        for run in runs(db, ex):
            if run.status in ("DONE", "SKIPPED"):
                continue
            step = _step(d, run.step)
            ex.current_step, ex.updated_at = step.name, utcnow()
            if run.status == "PENDING":
                run.status, run.started_at, run.attempt, run.error = "RUNNING", utcnow(), run.attempt + 1, None
                db.commit()
            if step.kind == "APPROVAL":
                run.status, run.message = "WAITING", step.guide
                ex.status = "WAITING"
                db.commit()
                return
            try:
                res = step.run(Ctx(db, ex, run))
            except Exception as exc:  # noqa: BLE001 - a step crash must end in a visible, retryable state
                log.exception("Workflow %s step %s crashed", ex.id, step.name)
                db.rollback()
                ex, run = db.get(WorkflowExecution, ex_id), db.get(WorkflowStepRun, run.id)
                res = Result.failed(f"단계 실행 중 오류: {type(exc).__name__}: {exc}"[:500])
            if res.status == "DONE":
                run.status, run.message, run.output, run.finished_at = "DONE", res.message, res.output or None, utcnow()
                ex.context = dict(ex.context or {}) | res.output
                db.commit()
                continue
            if res.status == "WAITING":
                run.status, run.message = "WAITING", res.message
                ex.status = "WAITING"
                db.commit()
                return
            run.status, run.error, run.finished_at = "FAILED", res.message, utcnow()
            ex.status, ex.error, ex.finished_at = "FAILED", f"‘{step.label}’ 단계 실패: {res.message}", utcnow()
            db.commit()
            log.warning("Workflow %s failed at %s: %s", ex.id, step.name, res.message)
            return
        ex.status, ex.current_step, ex.finished_at, ex.error = "COMPLETED", None, utcnow(), None
        db.commit()
        log.info("Workflow %s (%s) completed", ex.id, ex.workflow)
    finally:
        _release(db, ex_id)


def _waiting_run(db: Session, ex: WorkflowExecution, kinds: tuple[str, ...]) -> tuple[WorkflowStepRun, Step]:
    if ex.status not in ACTIVE:
        raise WorkflowError("진행 중인 워크플로가 아닙니다.", 409)
    d = definition(ex.workflow)
    for run in runs(db, ex):
        if run.status == "WAITING":
            step = _step(d, run.step)
            if step.kind in kinds:
                return run, step
            break
    raise WorkflowError("지금 처리할 승인·확인 단계가 없습니다.", 409)


def approve(db: Session, ex: WorkflowExecution, step_name: str, by: str, note: str | None) -> None:
    run, step = _waiting_run(db, ex, ("APPROVAL",))
    if run.step != step_name:
        raise WorkflowError("그 사이 단계가 바뀌었습니다. 새로고침한 뒤 다시 확인하세요.", 409)
    if step.on_approve:
        step.on_approve(Ctx(db, ex, run), by)  # may raise WorkflowError (nothing is marked approved then)
    run.status, run.decided_by, run.decision_note, run.finished_at = "DONE", by, (note or "").strip()[:1000] or None, utcnow()
    ex.status = "RUNNING"
    db.commit()
    advance(db, ex.id)


def reject(db: Session, ex: WorkflowExecution, step_name: str, by: str, note: str | None) -> None:
    run, step = _waiting_run(db, ex, ("APPROVAL",))
    if run.step != step_name:
        raise WorkflowError("그 사이 단계가 바뀌었습니다. 새로고침한 뒤 다시 확인하세요.", 409)
    run.status, run.decided_by, run.decision_note, run.finished_at = "REJECTED", by, (note or "").strip()[:1000] or None, utcnow()
    ex.status, ex.finished_at, ex.error = "REJECTED", utcnow(), f"‘{step.label}’ 단계에서 반려됨" + (f": {run.decision_note}" if run.decision_note else "")
    db.commit()


def skip(db: Session, ex: WorkflowExecution, step_name: str, by: str, note: str | None) -> None:
    run, step = _waiting_run(db, ex, ("USER", "WAIT"))
    if run.step != step_name or not step.skippable:
        raise WorkflowError("이 단계는 건너뛸 수 없습니다.", 409)
    run.status, run.decided_by, run.decision_note, run.finished_at = "SKIPPED", by, (note or "").strip()[:1000] or None, utcnow()
    ex.status = "RUNNING"
    db.commit()
    advance(db, ex.id)


def retry(db: Session, ex: WorkflowExecution) -> None:
    if ex.status != "FAILED":
        raise WorkflowError("실패한 워크플로만 다시 실행할 수 있습니다.", 409)
    if db.scalar(select(WorkflowExecution.id).where(WorkflowExecution.dedupe_key == ex.dedupe_key, WorkflowExecution.status.in_(ACTIVE),
                                                   WorkflowExecution.id != ex.id)):
        raise WorkflowError("같은 대상으로 진행 중인 다른 워크플로가 있습니다.", 409)
    for run in runs(db, ex):
        if run.status == "FAILED":
            run.status, run.finished_at = "PENDING", None  # attempt counter keeps growing
    ex.status, ex.error, ex.finished_at = "RUNNING", None, None
    db.commit()
    advance(db, ex.id)


def cancel(db: Session, ex: WorkflowExecution) -> None:
    if ex.status not in (*ACTIVE, "FAILED"):
        raise WorkflowError("이미 끝난 워크플로입니다.", 409)
    for run in runs(db, ex):
        if run.status in ("RUNNING", "WAITING", "PENDING", "FAILED"):
            run.status, run.finished_at, run.message = "SKIPPED", utcnow(), "취소됨"
    ex.status, ex.finished_at, ex.current_step = "CANCELLED", utcnow(), None
    db.commit()


def tick(db: Session) -> int:
    """Re-checks every waiting execution (worker loop). Returns how many were looked at."""
    rows = db.execute(select(WorkflowExecution.id, WorkflowExecution.workflow, WorkflowExecution.current_step, WorkflowExecution.status)
                      .where(WorkflowExecution.status.in_(ACTIVE))).all()
    ids = []
    for ex_id, wf, cur, st in rows:
        d = REGISTRY.get(wf)
        step = next((s for s in d.steps if s.name == cur), None) if d else None
        if st == "WAITING" and step is not None and step.kind == "APPROVAL":
            continue  # only a person's decision moves it on — nothing to check
        ids.append(ex_id)
    for ex_id in ids:
        try:
            advance(db, ex_id)
        except Exception:  # noqa: BLE001 - one broken execution must not stop the others
            log.exception("Workflow tick failed for %s", ex_id)
            db.rollback()
    return len(ids)
