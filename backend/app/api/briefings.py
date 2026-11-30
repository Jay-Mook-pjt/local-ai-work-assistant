"""Meeting briefing API (PI-2)."""

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request
from app.intelligence import briefing as svc
from app.models import Meeting, MeetingBriefing, Project

router = APIRouter(prefix="/api", tags=["briefings"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class BriefingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_date: date | None = None
    agenda: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=20)
    attendees: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=50)
    document_ids: list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]] = Field(default_factory=list, max_length=20)
    meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class BriefingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    project_name: str | None = None
    meeting_id: str | None
    meeting_title: str | None = None
    scheduled_date: date | None
    agenda: list[str]
    attendees: list[str]
    document_ids: list[str]
    status: str
    message: str | None
    notes: list[str] | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    stale: bool = False  # the project's records changed since it was made
    reused: bool = False


class BriefingDetail(BriefingOut):
    content: dict[str, Any] | None
    sources: list[dict[str, Any]] | None


def _out(db: DB, b: MeetingBriefing, model=BriefingOut, **extra):
    o = model.model_validate(b)
    p = db.get(Project, b.project_id)
    m = db.get(Meeting, b.meeting_id) if b.meeting_id else None
    o.project_name, o.meeting_title = (p.name if p else None), (m.title if m else None)
    o.stale = svc.is_stale(db, b) if b.status == "READY" else False
    for k, v in extra.items():
        setattr(o, k, v)
    return o


def _err(exc: svc.BriefingError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


@router.post("/projects/{project_id}/briefings", response_model=BriefingDetail, status_code=status.HTTP_201_CREATED)
@access.policy("briefing.create")
def create(project_id: Id, body: BriefingIn, db: DB, request: Request) -> BriefingDetail:
    """Record sections now; AI questions / agenda follow from the worker (poll until status READY)."""
    try:
        b, reused = svc.create(db, project_id, by=actor(request), **body.model_dump())
    except svc.BriefingError as exc:
        raise _err(exc) from exc
    if not reused:
        audit_request(db, request, "BRIEFING_CREATE", target_type="briefing", target_id=b.id, project_id=project_id,
                      detail={"scheduled_date": str(b.scheduled_date), "agenda": b.agenda})
    return _out(db, b, BriefingDetail, reused=reused)


@router.get("/projects/{project_id}/briefings", response_model=list[BriefingOut])
@access.policy("project.view")
def listing(project_id: Id, db: DB) -> list[BriefingOut]:
    rows = db.scalars(select(MeetingBriefing).where(MeetingBriefing.project_id == project_id).order_by(MeetingBriefing.created_at.desc()).limit(50))
    return [_out(db, b) for b in rows]


@router.get("/meetings/{meeting_id}/briefing", response_model=BriefingDetail | None)
@access.policy("project.view")
def for_meeting(meeting_id: Id, db: DB, request: Request) -> BriefingDetail | None:
    m = db.get(Meeting, meeting_id)
    if m is None:
        raise HTTPException(404, "회의를 찾을 수 없습니다.")
    access.require_on(db, request, "project.view", m.project_id, m.created_by, not_found="회의를 찾을 수 없습니다.", target=("meeting", m.id))  # SI-K
    b = db.scalar(select(MeetingBriefing).where(MeetingBriefing.meeting_id == meeting_id).order_by(MeetingBriefing.created_at.desc()).limit(1))
    return _out(db, b, BriefingDetail) if b else None


def _load(db: DB, briefing_id: str, request: Request, perm: str = "project.view") -> MeetingBriefing:
    """SI-K: the permission in the briefing's project (deleting: intel.manage, or the briefing's creator)."""
    b = db.get(MeetingBriefing, briefing_id)
    if b is None:
        raise HTTPException(404, "브리핑을 찾을 수 없습니다.")
    access.require_on(db, request, perm, b.project_id, b.created_by, owner_too=perm == "intel.manage", not_found="브리핑을 찾을 수 없습니다.",
                      target=("briefing", b.id))
    return b


@router.get("/briefings/{briefing_id}", response_model=BriefingDetail)
@access.policy("project.view")
def detail(briefing_id: Id, db: DB, request: Request) -> BriefingDetail:
    return _out(db, _load(db, briefing_id, request), BriefingDetail)


@router.post("/briefings/{briefing_id}/regenerate", response_model=BriefingDetail, status_code=status.HTTP_201_CREATED)
@access.policy("briefing.create")
def regenerate(briefing_id: Id, db: DB, request: Request) -> BriefingDetail:
    """A new briefing with the same inputs on the current records (the earlier one is kept)."""
    try:
        nb = svc.regenerate(db, _load(db, briefing_id, request, "briefing.create"), actor(request))
    except svc.BriefingError as exc:
        raise _err(exc) from exc
    return _out(db, nb, BriefingDetail)


@router.delete("/briefings/{briefing_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("intel.manage")
def delete(briefing_id: Id, db: DB, request: Request) -> Response:
    b = _load(db, briefing_id, request, "intel.manage")
    pid = b.project_id
    db.delete(b)
    db.commit()
    audit_request(db, request, "DELETE", target_type="briefing", target_id=briefing_id, project_id=pid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
