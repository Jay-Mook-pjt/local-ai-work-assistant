"""Single background worker: polls the SQLite job queue and runs the pipeline.

Run from backend/:  .venv/bin/python -m worker.main
"""

import app.offline  # noqa: F401, I001 - must precede any model-library import

import logging
import os
import signal
import socket
import threading

from app.config import get_settings
from app.db.session import SessionLocal, init_db
from app.logging_config import setup_logging
from app.services import background_jobs, job_service
from app.services.knowledge import index as _knowledge_index  # noqa: F401 - registers the document_index job
from app.services.report import generate as _report_generate  # noqa: F401 - registers the report_generate job
from app.intelligence import briefing as _briefing  # noqa: F401 - registers the briefing_generate job
from app.intelligence import decisions as _decisions  # noqa: F401 - registers the decision_certainty job
from app.services import semantic as _semantic  # noqa: F401 - registers the embed_index job
from app.intelligence import risk as _risk  # noqa: F401 - registers the risk_summary job
from app.agents import change_impact_agent as _cia, requirement_candidate_agent as _rca  # noqa: F401, E402 - SI-H jobs
from app.workflows import definitions as _workflow_definitions  # noqa: F401 - registers the built-in workflows
from app.workflows import engine as workflow_engine
from worker import pipeline

log = logging.getLogger("worker")
stop = threading.Event()


def run_once(worker_id: str) -> bool:
    """Claim and process one job — meeting analyses first, then other background work.
    Returns True if a job was processed."""
    with SessionLocal() as db:
        job = job_service.claim_next(db, worker_id)
        if job is not None:
            log.info("Claimed job %s (meeting %s)", job.id, job.meeting_id)
            pipeline.run(db, job)
            log.info("Job %s finished with %s", job.id, job.status)
            workflow_engine.tick(db)  # a workflow may have been waiting for this analysis
            return True
        bg = background_jobs.claim_next(db, worker_id)
        if bg is None:
            workflow_engine.tick(db)  # waiting workflows notice finished jobs / the person's actions
            return False
        log.info("Claimed background job %s (%s)", bg.id, bg.kind)
        background_jobs.run(db, bg)
        log.info("Background job %s finished with %s", bg.id, bg.status)
        workflow_engine.tick(db)
        return True


def main() -> None:
    settings = get_settings()
    setup_logging(settings, filename="worker.log")
    init_db()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    with SessionLocal() as db:
        n = job_service.fail_interrupted(db) + background_jobs.fail_interrupted(db)
        if n:
            log.warning("Marked %d interrupted job(s) as FAILED", n)

    log.info("Worker %s started (poll every %.1fs)", worker_id, settings.worker_poll_seconds)
    while not stop.is_set():
        try:
            if not run_once(worker_id):
                stop.wait(settings.worker_poll_seconds)
        except Exception:  # noqa: BLE001 - keep the worker alive (e.g. DB briefly locked)
            log.exception("Worker loop error")
            stop.wait(settings.worker_poll_seconds)
    log.info("Worker stopped")


if __name__ == "__main__":
    main()
