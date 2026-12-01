"""FastAPI entrypoint. Run: uvicorn app.main:app --host 127.0.0.1 --port 8000"""

import app.offline  # noqa: F401, I001 - must precede any model-library import

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin as admin_api, analysis, audio, auth as auth_api, briefings, chat, decision_threads, findings as findings_api, documents, emails, glossary, governance, health, intelligence, jobs, knowledge, mail as mail_api, meetings, projects, report_templates, reports, risks, workflows, settings as settings_api, si_deliv, si_projects, si_quality, si_req, si_wbs, tasks, work, workspace, dev, quality_flow, me_reports
from app.config import get_settings
from app.core import access
from app.core.security import AuthMiddleware
from app.db.session import init_db
from app.logging_config import setup_logging

settings = get_settings()
setup_logging(settings)
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    for sub in ("audio/original", "audio/processed", "transcripts", "minutes", "exports"):
        (settings.storage_dir / sub).mkdir(parents=True, exist_ok=True)
    init_db()
    from app.db.session import SessionLocal  # noqa: PLC0415
    from app.services.chat import store as chat_store  # noqa: PLC0415

    with SessionLocal() as db:
        if n := chat_store.fail_interrupted(db):
            log.warning("Marked %d unfinished chat answer(s) as FAILED", n)
    log.info("Backend started (env=%s, llm=%s)", settings.app_env, settings.llm_model)
    yield
    log.info("Backend stopped")


app = FastAPI(title="Personal AI Work Assistant", version="0.1.0", lifespan=lifespan,
              dependencies=[Depends(access.project_path_guard)])  # SI-C: project.view on every /{project_id} route
app.add_middleware(AuthMiddleware)  # PHASE C: session required for /api (added first → runs after CORS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (health.router, meetings.router, audio.router, analysis.router, jobs.router, settings_api.router, documents.router, emails.router, glossary.router, projects.router, auth_api.router, governance.router, tasks.router, knowledge.router, chat.router, reports.router, mail_api.router, workflows.router, briefings.router, findings_api.router, decision_threads.router, risks.router, intelligence.router, si_projects.router, si_wbs.router, si_req.router, si_deliv.router, si_quality.router, report_templates.router, admin_api.router, workspace.router, work.router, dev.router, quality_flow.router, me_reports.router):
    app.include_router(r)
