from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request

from app.core import access
from app.api.deps import DB
from app.models import Job, Meeting
from app.schemas.meeting import JobOut

router = APIRouter(prefix="/api", tags=["jobs"])


@router.get("/jobs/{id}", response_model=JobOut)
@access.policy("project.view")
def get_job(id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")], db: DB, request: Request) -> JobOut:  # noqa: A002
    job = db.get(Job, id)
    m = db.get(Meeting, job.meeting_id) if job is not None else None
    if job is None or m is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    access.require_on(db, request, "project.view", m.project_id, m.created_by, not_found="작업을 찾을 수 없습니다.", target=("job", job.id))  # SI-K: follows its meeting
    return JobOut.model_validate(job)
