"""Project intelligence dashboard (PI-8): one read-only view of a project's records, rules and risk signals."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path

from app.core import access
from app.api.deps import DB
from app.intelligence import engine, overview
from app.models import Project

router = APIRouter(prefix="/api", tags=["intelligence"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.get("/projects/{project_id}/intelligence")
@access.policy("project.view")
def project_intelligence(project_id: Id, db: DB) -> dict[str, Any]:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    try:
        return overview.build(db, project_id)
    except engine.IntelError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
