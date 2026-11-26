"""Generic background work queue (PHASE C) — document indexing, reports, workflow steps.

    register("document_index", handler)          # handler(ctx) runs the job; use ctx.step(name, fn)
    enqueue(db, "document_index", dedupe_key=f"doc:{id}", payload={...})

* One worker, one job at a time (meeting jobs first) — same memory rule as the pipeline.
* dedupe_key: a second unfinished job with the same key → DuplicateJobError (409).
* Steps are recorded; on retry, steps that already finished are skipped (their output is reused).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import BackgroundJob, BackgroundJobStep, utcnow

log = logging.getLogger(__name__)
ACTIVE = ("PENDING", "RUNNING")


class DuplicateJobError(Exception):
    pass


class JobFailed(Exception):
    """Raised by a handler for an expected, user-facing failure."""


@dataclass
class Ctx:
    db: Session
    job: BackgroundJob

    def progress(self, pct: int, message: str) -> None:
        self.job.progress, self.job.message = max(0, min(100, pct)), message
        self.db.commit()

    def step(self, name: str, fn: Callable[[], dict | None]) -> dict | None:
        """Runs one stage unless an earlier attempt already finished it."""
        done = self.db.scalar(select(BackgroundJobStep).where(BackgroundJobStep.job_id == self.job.id, BackgroundJobStep.name == name,
                                                              BackgroundJobStep.status == "DONE"))
        if done is not None:
            return done.output
        row = BackgroundJobStep(job_id=self.job.id, name=name, attempt=self.job.attempts)
        self.db.add(row)
        self.db.commit()
        try:
            out = fn()
        except Exception as exc:
            self.db.rollback()
            row.status, row.error, row.finished_at = "FAILED", f"{type(exc).__name__}: {exc}"[:4000], utcnow()
            self.db.commit()
            raise
        row.status, row.output, row.finished_at = "DONE", out, utcnow()
        self.db.commit()
        return out


HANDLERS: dict[str, Callable[[Ctx], dict | None]] = {}


def register(kind: str, handler: Callable[[Ctx], dict | None]) -> None:
    HANDLERS[kind] = handler


def enqueue(db: Session, kind: str, *, payload: dict | None = None, project_id: str | None = None, target_type: str | None = None,
            target_id: str | None = None, dedupe_key: str | None = None, created_by: str = "system") -> BackgroundJob:
    if kind not in HANDLERS:
        raise ValueError(f"등록되지 않은 작업 종류입니다: {kind}")
    if dedupe_key and db.scalar(select(BackgroundJob.id).where(BackgroundJob.dedupe_key == dedupe_key, BackgroundJob.status.in_(ACTIVE))):
        raise DuplicateJobError("같은 작업이 이미 대기 중이거나 실행 중입니다.")
    job = BackgroundJob(kind=kind, payload=payload, project_id=project_id, target_type=target_type, target_id=target_id, dedupe_key=dedupe_key,
                        created_by=created_by, message="대기 중")
    db.add(job)
    db.commit()
    return job


def claim_next(db: Session, worker_id: str) -> BackgroundJob | None:
    candidate = db.scalar(select(BackgroundJob.id).where(BackgroundJob.status == "PENDING").order_by(BackgroundJob.created_at).limit(1))
    if candidate is None:
        return None
    r = db.execute(update(BackgroundJob).where(BackgroundJob.id == candidate, BackgroundJob.status == "PENDING")
                   .values(status="RUNNING", worker_id=worker_id, started_at=utcnow(), attempts=BackgroundJob.attempts + 1)
                   .execution_options(synchronize_session=False))
    if r.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    job = db.get(BackgroundJob, candidate)
    db.refresh(job)
    return job


def run(db: Session, job: BackgroundJob) -> None:
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise JobFailed(f"처리기가 없는 작업 종류입니다: {job.kind}")
        result = handler(Ctx(db, job))
        job.status, job.result, job.progress, job.message, job.error = "COMPLETED", result, 100, "완료", None
    except JobFailed as exc:
        db.rollback()
        job.status, job.error = "FAILED", str(exc)
    except Exception as exc:  # noqa: BLE001 - one job must not kill the worker
        log.exception("Background job %s crashed", job.id)
        db.rollback()
        job.status, job.error = "FAILED", f"예상하지 못한 오류: {type(exc).__name__}: {exc}"[:4000]
    job.finished_at = utcnow()
    db.commit()


def retry(db: Session, job_id: str) -> BackgroundJob:
    """FAILED → PENDING again; finished steps are skipped on the next run."""
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise LookupError("작업을 찾을 수 없습니다.")
    if job.status != "FAILED":
        raise DuplicateJobError("실패한 작업만 다시 실행할 수 있습니다.")
    if job.dedupe_key and db.scalar(select(BackgroundJob.id).where(BackgroundJob.dedupe_key == job.dedupe_key, BackgroundJob.status.in_(ACTIVE))):
        raise DuplicateJobError("같은 작업이 이미 대기 중이거나 실행 중입니다.")
    job.status, job.error, job.message, job.finished_at = "PENDING", None, "다시 실행 대기", None
    db.commit()
    return job


def fail_interrupted(db: Session) -> int:
    jobs = db.scalars(select(BackgroundJob).where(BackgroundJob.status == "RUNNING")).all()
    for j in jobs:
        j.status, j.error, j.finished_at = "FAILED", "작업자가 처리 중에 중지되었습니다. 다시 실행하세요.", utcnow()
    db.commit()
    return len(jobs)


def summary(job: BackgroundJob) -> dict[str, Any]:
    return {k: getattr(job, k) for k in ("id", "kind", "status", "progress", "message", "error", "attempts", "created_at", "finished_at")}
