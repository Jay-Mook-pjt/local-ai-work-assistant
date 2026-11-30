"""Continuity findings (PI-1 table, PI-3 rule checks): search and re-check. Read-only except `rescan`,
which only rewrites RULE rows — never tasks, decisions or issues."""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select

from app.api.deps import DB
from app.core import access
from app.core.security import audit_request
from app.intelligence import ASPECT_LABEL, FINDING_LABEL, FINDING_TYPES, ORIGIN_LABEL, rules
from app.models import ContinuityFinding, Meeting, Project

router = APIRouter(prefix="/api", tags=["findings"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None
    meeting_id: str
    meeting_title: str | None = None
    meeting_date: date | None = None
    finding_type: str
    type_label: str = ""
    aspect: str
    aspect_label: str = ""
    target_type: str
    target_ref: str | None
    ref_meeting_id: str | None
    ref_meeting_title: str | None = None
    ref_meeting_date: date | None = None
    subject: str
    before: str | None
    after: str | None
    evidence: str | None
    timestamp: str | None
    origin: str
    origin_label: str = ""
    review_status: str
    note: str | None
    active: bool
    updated_at: datetime


class FindingList(BaseModel):
    items: list[FindingOut]
    counts: dict[str, int]  # per finding type, over the filters except `type`
    total: int


def _out(rows: list[ContinuityFinding], db: DB) -> list[FindingOut]:
    ids = {f.meeting_id for f in rows} | {f.ref_meeting_id for f in rows if f.ref_meeting_id}
    ms = {m.id: m for m in db.scalars(select(Meeting).where(Meeting.id.in_(ids)))} if ids else {}
    out = []
    for f in rows:
        o = FindingOut.model_validate(f)
        m, r = ms.get(f.meeting_id), ms.get(f.ref_meeting_id or "")
        o.meeting_title, o.meeting_date = (m.title, m.meeting_date) if m else (None, None)
        o.ref_meeting_title, o.ref_meeting_date = (r.title, r.meeting_date) if r else (None, None)
        o.type_label, o.aspect_label = FINDING_LABEL.get(f.finding_type, f.finding_type), ASPECT_LABEL.get(f.aspect, f.aspect)
        o.origin_label = ORIGIN_LABEL.get(f.origin, f.origin)
        out.append(o)
    return out


def _escape(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/projects/{project_id}/findings", response_model=FindingList)
@access.policy("project.view")
def project_findings(
    project_id: Id,
    db: DB,
    type: Annotated[str | None, Query(pattern="^(" + "|".join(FINDING_TYPES) + ")$")] = None,  # noqa: A002
    aspect: Annotated[str | None, Query(pattern="^(" + "|".join(ASPECT_LABEL) + ")$")] = None,
    target: Annotated[str | None, Query(pattern="^(TASK|DECISION|ISSUE)$")] = None,
    origin: Annotated[str | None, Query(pattern="^(ANALYSIS|RULE|MIGRATED)$")] = None,
    meeting_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    include_inactive: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> FindingList:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    base = select(ContinuityFinding).where(ContinuityFinding.project_id == project_id)
    if not include_inactive:
        base = base.where(ContinuityFinding.active.is_(True))
    if aspect:
        base = base.where(ContinuityFinding.aspect == aspect)
    if target:
        base = base.where(ContinuityFinding.target_type == target)
    if origin:
        base = base.where(ContinuityFinding.origin == origin)
    if meeting_id:
        base = base.where(ContinuityFinding.meeting_id == meeting_id)
    if q and q.strip():
        like = f"%{_escape(q.strip())}%"
        base = base.where(or_(*(c.ilike(like, escape="\\") for c in (ContinuityFinding.subject, ContinuityFinding.before, ContinuityFinding.after,
                                                                     ContinuityFinding.evidence, ContinuityFinding.note))))
    counts: dict[str, int] = {}
    for f in db.scalars(base):
        counts[f.finding_type] = counts.get(f.finding_type, 0) + 1
    if type:
        base = base.where(ContinuityFinding.finding_type == type)
    rows = list(db.scalars(base.join(Meeting, Meeting.id == ContinuityFinding.meeting_id)
                           .order_by(Meeting.meeting_date.desc(), ContinuityFinding.finding_type, ContinuityFinding.created_at).limit(limit)))
    return FindingList(items=_out(rows, db), counts=counts, total=counts.get(type, 0) if type else sum(counts.values()))


@router.get("/meetings/{meeting_id}/findings", response_model=list[FindingOut])
@access.policy("project.view")
def meeting_findings(meeting_id: Id, db: DB, request: Request) -> list[FindingOut]:
    m = db.get(Meeting, meeting_id)
    if m is None:
        raise HTTPException(404, "회의를 찾을 수 없습니다.")
    access.require_on(db, request, "project.view", m.project_id, m.created_by, not_found="회의를 찾을 수 없습니다.", target=("meeting", m.id))  # SI-K
    rows = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == meeting_id, ContinuityFinding.active.is_(True))
                           .order_by(ContinuityFinding.finding_type, ContinuityFinding.created_at)))
    return _out(rows, db)


@router.post("/projects/{project_id}/findings/rescan", response_model=dict[str, int])
@access.policy("intel.manage")
def rescan(project_id: Id, db: DB, request: Request) -> dict[str, int]:
    """Re-runs the rule checks on every meeting of the project (adds / deactivates RULE rows only)."""
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    counts = rules.sync_project(db, project_id)
    audit_request(db, request, "FINDINGS_RESCAN", target_type="project", target_id=project_id, project_id=project_id, detail=counts)
    return counts
