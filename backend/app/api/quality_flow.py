"""Role-based workspace PHASE 7: test & defect workflow views (services/quality_flow.py). Read-only; results, defects and
defect moves keep using the SI-I routes (api/si_quality.py)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request

from app.api.deps import DB
from app.core import access
from app.core.security import current_user
from app.models import Project
from app.services import quality_flow as qf
from app.services import workspace_view as wv
from app.services.si import SIError, quality

router = APIRouter(tags=["quality"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.get("/api/test-runs/{rid}/execute")
@access.policy("project.view")
def execute_view(rid: Hex, db: DB, request: Request) -> dict:
    try:
        run = quality.get_run(db, rid)
    except SIError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    access.require(db, request, "project.view", run.project_id)
    return qf.execute_view(db, run, current_user(request))


@router.get("/api/quality/retest")
@access.policy("login")
def retest_queue(db: DB, request: Request, project: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> list[dict]:
    """RESOLVED defects of the user's visible projects (a hidden project answers 404)."""
    try:
        projects = wv.scope(db, current_user(request), project)
    except wv.ScopeError as exc:
        raise HTTPException(404, str(exc)) from exc
    return qf.retest_queue(db, current_user(request), projects)


@router.get("/api/projects/{project_id}/quality/coverage")
@access.policy("project.view")
def coverage(project_id: Hex, db: DB) -> dict:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return qf.coverage(db, project_id)
