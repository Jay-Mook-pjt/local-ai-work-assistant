"""Role-based workspace PHASE 3: dashboards for the PL, developer (and member) and QA workspaces. Read-only; the
user's visible projects only (a project the user cannot see answers 404). The PM dashboard is GET /api/dashboard."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.deps import DB
from app.core import access
from app.core.security import current_user
from app.services import workspace_view as wv

router = APIRouter(prefix="/api/workspace", tags=["workspace"])
ProjectQ = Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")]


def _scope(db, request: Request, project: str | None):
    try:
        return wv.scope(db, current_user(request), project)
    except wv.ScopeError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/developer")
@access.policy("login")
def developer_view(db: DB, request: Request, project: ProjectQ = None) -> dict:
    return wv.developer(db, current_user(request), _scope(db, request, project), date.today())


@router.get("/qa")
@access.policy("login")
def qa_view(db: DB, request: Request, project: ProjectQ = None) -> dict:
    return wv.qa(db, current_user(request), _scope(db, request, project), date.today())


@router.get("/pl")
@access.policy("login")
def pl_view(db: DB, request: Request, project: ProjectQ = None) -> dict:
    return wv.pl(db, current_user(request), _scope(db, request, project), date.today())


@router.get("/my-work")
@access.policy("login")
def my_work(db: DB, request: Request, project: ProjectQ = None, include_done: bool = False) -> dict:
    """PHASE 4 My Tasks: WBS items, meeting tasks, defects and test runs assigned to me (finished ones: last 30 days)."""
    projects = _scope(db, request, project)
    return {"today": date.today().isoformat(), "projects": [{"id": p.id, "code": p.project_code, "name": p.name} for p in projects],
            "items": wv.my_items(db, current_user(request), projects, date.today(), include_done=include_done)}


@router.get("/my-schedule")
@access.policy("login")
def my_schedule(db: DB, request: Request, project: ProjectQ = None, days: Annotated[int, Query(ge=1, le=60)] = 14) -> dict:
    """PHASE 4 My Schedule (decision D5): dates of my work, milestones, project ends and meetings on file."""
    return wv.my_schedule(db, current_user(request), _scope(db, request, project), date.today(), days)
