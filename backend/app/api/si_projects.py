"""SI-C API: portfolio, project organisation (members · phases · closing), access info and
traceability links. Every route needs a session (AuthMiddleware) and checks the project permission."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import Project, ProjectMember, TraceabilityLink, User
from app.services.si import SIError, portfolio, project_org, trace, trace_view

router = APIRouter(tags=["si"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
ProjectRole = Literal["PM", "PL", "DEVELOPER", "MEMBER", "TESTER"]
PhaseStatus = Literal["PLANNED", "IN_PROGRESS", "DONE"]


def _err(exc: SIError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _strip(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


# ---- access / users ------------------------------------------------------------------------------------


@router.get("/api/me/access")
@access.policy("login")
def my_access(db: DB, request: Request, project_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> dict:
    u = current_user(request)
    out: dict[str, Any] = {"user_id": u.id, "username": u.username, "system_role": access.system_role(u), "role_label": access.ROLE_LABEL.get(access.system_role(u), ""),
                           "can_create_project": access.can_create_project(u), "is_admin": access.is_admin(u),
                           "display_name": u.display_name}
    # role-based workspace PHASE 1: every active project with the user's role there, and the workspace to open by default
    rows = db.execute(select(Project.id, Project.project_code, Project.name, ProjectMember.project_role)
                      .join(ProjectMember, ProjectMember.project_id == Project.id)
                      .where(ProjectMember.user_id == u.id, ProjectMember.left_at.is_(None), Project.status != "ARCHIVED")
                      .order_by(Project.name)).all()
    out["projects"] = [{"project_id": pid, "project_code": code, "name": name, "project_role": role, "role_label": access.ROLE_LABEL.get(role, role),
                        "workspace": access.WORKSPACE_OF.get(role, "MEMBER")} for pid, code, name, role in rows]
    out["workspace"] = access.primary_workspace(u, [r[3] for r in rows])
    # Conversational assistant PHASE 1: what the user may do in at least one project (the menu hides what they may do nowhere)
    out["permissions_any"] = sorted(access.PERMISSIONS) if access.is_admin(u) else sorted({p for perm_list in
                                                                                     (access.permissions(db, u, r[0]) for r in rows) for p in perm_list})
    if project_id:
        access.require(db, request, "project.view", project_id)
        role = access.project_role(db, u, project_id)
        out |= {"project_id": project_id, "project_role": role, "permissions": access.permissions(db, u, project_id),
                "project_workspace": access.WORKSPACE_OF.get(role, "PM" if access.is_admin(u) else "MEMBER") if role or access.is_admin(u) else None}
    return out


@router.get("/api/users")
@access.policy("login")
def list_users(db: DB) -> list[dict]:
    """Names for choosing project members (no other account data)."""
    return [{"id": u.id, "username": u.username, "display_name": u.display_name or u.username, "system_role": access.system_role(u)}
            for u in db.scalars(select(User).where(User.disabled.is_(False)).order_by(User.username))]


# ---- portfolio -----------------------------------------------------------------------------------------


@router.get("/api/portfolio")
@access.policy("login")
def get_portfolio(db: DB, request: Request, include_archived: bool = False) -> dict:
    return portfolio.build(db, current_user(request), include_archived=include_archived)


@router.get("/api/portfolio/common-issues")
@access.policy("login")
def get_common_issues(db: DB, request: Request) -> dict:
    return portfolio.common_issues(db, current_user(request))


# ---- members -------------------------------------------------------------------------------------------


class MemberIn(BaseModel):
    user_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    project_role: ProjectRole
    responsibility: str | None = Field(default=None, max_length=500)

    @field_validator("responsibility")
    @classmethod
    def _resp(cls, v: str | None) -> str | None:
        return _strip(v)


class MemberPatch(BaseModel):
    project_role: ProjectRole | None = None
    responsibility: str | None = Field(default=None, max_length=500)

    @field_validator("responsibility")
    @classmethod
    def _resp(cls, v: str | None) -> str | None:
        return _strip(v)


@router.get("/api/projects/{project_id}/members")
@access.policy("project.view")
def get_members(project_id: Hex, db: DB, include_left: bool = False) -> list[dict]:
    try:
        return project_org.members(db, project_id, include_left=include_left)
    except SIError as exc:
        raise _err(exc) from exc


@router.post("/api/projects/{project_id}/members", status_code=201)
@access.policy("project.members")
def post_member(project_id: Hex, body: MemberIn, db: DB, request: Request) -> dict:
    access.require(db, request, "project.members", project_id)
    try:
        m = project_org.add_member(db, project_id, user_id=body.user_id, project_role=body.project_role, responsibility=body.responsibility, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_MEMBER_ADD", target_type="project_member", target_id=m.id, project_id=project_id,
                  detail={"user_id": body.user_id, "project_role": body.project_role})
    return project_org.member_out(m, db.get(User, m.user_id))


@router.patch("/api/projects/{project_id}/members/{member_id}")
@access.policy("project.members")
def patch_member(project_id: Hex, member_id: Hex, body: MemberPatch, db: DB, request: Request) -> dict:
    access.require(db, request, "project.members", project_id)
    values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if not (k == "project_role" and v is None)}
    try:
        m = project_org.update_member(db, project_id, member_id, values=values, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_MEMBER_UPDATE", target_type="project_member", target_id=m.id, project_id=project_id, detail=values)
    return project_org.member_out(m, db.get(User, m.user_id))


@router.delete("/api/projects/{project_id}/members/{member_id}")
@access.policy("project.members")
def delete_member(project_id: Hex, member_id: Hex, db: DB, request: Request) -> dict:
    """Ends the membership (left_at); the row and its history stay."""
    access.require(db, request, "project.members", project_id)
    try:
        m = project_org.remove_member(db, project_id, member_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_MEMBER_REMOVE", target_type="project_member", target_id=m.id, project_id=project_id, detail={"user_id": m.user_id})
    return project_org.member_out(m, db.get(User, m.user_id))


# ---- phases --------------------------------------------------------------------------------------------


class PhaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    seq: int | None = Field(default=None, ge=0, le=10000)
    status: PhaseStatus = "PLANNED"
    planned_start: date | None = None
    planned_end: date | None = None
    actual_start: date | None = None
    actual_end: date | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("단계 이름을 입력하세요.")
        return v


class PhasePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    seq: int | None = Field(default=None, ge=0, le=10000)
    status: PhaseStatus | None = None
    planned_start: date | None = None
    planned_end: date | None = None
    actual_start: date | None = None
    actual_end: date | None = None


@router.get("/api/projects/{project_id}/phases")
@access.policy("project.view")
def get_phases(project_id: Hex, db: DB) -> dict:
    try:
        rows = project_org.phases(db, project_id)
    except SIError as exc:
        raise _err(exc) from exc
    cur = project_org.current_phase(rows)
    return {"phases": [project_org.phase_out(p) for p in rows], "current_phase_id": cur.id if cur else None, "template": list(project_org.DEFAULT_PHASES)}


@router.post("/api/projects/{project_id}/phases", status_code=201)
@access.policy("project.edit")
def post_phase(project_id: Hex, body: PhaseIn, db: DB, request: Request) -> dict:
    access.require(db, request, "project.edit", project_id)
    try:
        ph = project_org.add_phase(db, project_id, values=body.model_dump(), by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_PHASE_ADD", target_type="project_phase", target_id=ph.id, project_id=project_id, detail={"name": ph.name})
    return project_org.phase_out(ph)


@router.post("/api/projects/{project_id}/phases/template", status_code=201)
@access.policy("project.edit")
def post_phase_template(project_id: Hex, db: DB, request: Request) -> dict:
    access.require(db, request, "project.edit", project_id)
    try:
        rows = project_org.apply_template(db, project_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_PHASE_TEMPLATE", target_type="project", target_id=project_id, project_id=project_id, detail={"count": len(rows)})
    return {"phases": [project_org.phase_out(p) for p in rows]}


@router.patch("/api/projects/{project_id}/phases/{phase_id}")
@access.policy("project.edit")
def patch_phase(project_id: Hex, phase_id: Hex, body: PhasePatch, db: DB, request: Request) -> dict:
    access.require(db, request, "project.edit", project_id)
    values = body.model_dump(exclude_unset=True)
    for k in ("name", "seq", "status"):  # required columns: an explicit null means 'leave as is'
        if k in values and values[k] is None:
            values.pop(k)
    if "name" in values:
        values["name"] = values["name"].strip()
        if not values["name"]:
            raise HTTPException(422, "단계 이름을 입력하세요.")
    try:
        ph = project_org.update_phase(db, project_id, phase_id, values=values, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_PHASE_UPDATE", target_type="project_phase", target_id=ph.id, project_id=project_id,
                  detail={k: (v.isoformat() if isinstance(v, date) else v) for k, v in values.items()})
    return project_org.phase_out(ph)


@router.delete("/api/projects/{project_id}/phases/{phase_id}", status_code=204)
@access.policy("project.edit")
def delete_phase(project_id: Hex, phase_id: Hex, db: DB, request: Request) -> None:
    access.require(db, request, "project.edit", project_id)
    try:
        project_org.delete_phase(db, project_id, phase_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_PHASE_DELETE", target_type="project_phase", target_id=phase_id, project_id=project_id)


# ---- closing / history ---------------------------------------------------------------------------------


class CloseIn(BaseModel):
    note: str | None = Field(default=None, max_length=5000)


def _project_state(p) -> dict:
    return {"id": p.id, "status": p.status, "closed_at": p.closed_at.isoformat() if p.closed_at else None, "closing_note": p.closing_note}


@router.post("/api/projects/{project_id}/close")
@access.policy("project.close")
def close_project(project_id: Hex, body: CloseIn, db: DB, request: Request) -> dict:
    access.require(db, request, "project.close", project_id)
    try:
        p = project_org.close(db, project_id, note=body.note, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_CLOSE", target_type="project", target_id=project_id, project_id=project_id)
    return _project_state(p)


@router.post("/api/projects/{project_id}/reopen")
@access.policy("project.close")
def reopen_project(project_id: Hex, db: DB, request: Request) -> dict:
    access.require(db, request, "project.close", project_id)
    try:
        p = project_org.reopen(db, project_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PROJECT_REOPEN", target_type="project", target_id=project_id, project_id=project_id)
    return _project_state(p)


@router.get("/api/projects/{project_id}/org-history")
@access.policy("project.view")
def org_history(project_id: Hex, db: DB) -> list[dict]:
    """Change history of the project's own fields, members and phases (newest first)."""
    from app.models import EntityHistory  # noqa: PLC0415

    rows = db.scalars(select(EntityHistory).where(EntityHistory.project_id == project_id,
                                                  EntityHistory.target_type.in_(("PROJECT", "PROJECT_MEMBER", "PROJECT_PHASE")))
                      .order_by(EntityHistory.at.desc()).limit(300))
    return [{"id": h.id, "target_type": h.target_type, "target_id": h.target_id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value,
             "changed_by": h.changed_by, "source": h.source, "at": h.at.isoformat()} for h in rows]


# ---- traceability links --------------------------------------------------------------------------------

ObjType = Literal["REQUIREMENT", "CHANGE_REQUEST", "WBS", "TASK", "MEETING", "DECISION", "ISSUE", "DELIVERABLE", "TEST_CASE", "TEST_RESULT", "DEFECT", "DOCUMENT"]
Relation = Literal["DERIVED_FROM", "IMPLEMENTS", "VALIDATES", "DEPENDS_ON", "RELATED_TO", "CHANGED_BY", "DISCUSSED_IN", "APPROVED_BY", "EVIDENCED_BY"]


class LinkIn(BaseModel):
    source_type: ObjType
    source_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    relation_type: Relation
    target_type: ObjType
    target_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    note: str | None = Field(default=None, max_length=1000)
    evidence_reference: dict[str, Any] | None = None


class LinkDecision(BaseModel):
    approve: bool


@router.get("/api/trace/rules")
@access.policy("login")
def trace_rules() -> dict:
    return {"types": [{"type": t, "label": trace.TYPE_LABEL[t], "available": t in trace.RESOLVERS} for t in trace.OBJECT_TYPES],
            "relations": [{"relation": r, "label": trace.RELATION_LABEL[r],
                           "pairs": [{"sources": sorted(s), "targets": sorted(t)} for s, t in trace.RULES[r]]} for r in trace.RELATIONS]}


@router.post("/api/projects/{project_id}/links", status_code=201)
@access.policy("link.create")
def post_link(project_id: Hex, body: LinkIn, db: DB, request: Request) -> dict:
    access.require(db, request, "link.create", project_id)
    if body.evidence_reference is not None and len(str(body.evidence_reference)) > 2000:
        raise HTTPException(422, "근거 정보가 너무 깁니다.")
    try:
        link = trace.create_link(db, project_id, source_type=body.source_type, source_id=body.source_id, relation=body.relation_type,
                                 target_type=body.target_type, target_id=body.target_id, by=actor(request), note=_strip(body.note),
                                 evidence=body.evidence_reference)
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TRACE_LINK_CREATE", target_type="trace_link", target_id=link.id, project_id=project_id,
                  detail={"source": f"{link.source_type}:{link.source_id}", "relation": link.relation_type, "target": f"{link.target_type}:{link.target_id}"})
    return trace.link_out(link)


@router.get("/api/projects/{project_id}/links")
@access.policy("project.view")
def get_links(project_id: Hex, db: DB, status: Literal["CONFIRMED", "PROPOSED", "REJECTED"] | None = None) -> list[dict]:
    return [trace.link_out(x) for x in trace.list_links(db, project_id, status=status)]


@router.get("/api/projects/{project_id}/links/of/{obj_type}/{obj_id}")
@access.policy("project.view")
def get_links_of(project_id: Hex, obj_type: ObjType, obj_id: Hex, db: DB, include_proposed: bool = True) -> dict:
    try:
        return trace.links_of(db, project_id, obj_type, obj_id, include_proposed=include_proposed)
    except SIError as exc:
        raise _err(exc) from exc


@router.get("/api/projects/{project_id}/trace/integrity")
@access.policy("project.view")
def get_integrity(project_id: Hex, db: DB) -> dict:
    """Stored links whose object is gone or now in another project, with readable labels (report only)."""
    rep = trace.integrity(db, project_id)
    for p in rep["problems"]:
        link = db.get(TraceabilityLink, p["link_id"])
        other_side = ("target", link.target_type, link.target_id) if p["side"] == "source" else ("source", link.source_type, link.source_id)
        o = trace.resolve(db, other_side[1], other_side[2]) if other_side[1] in trace.RESOLVERS else None
        p |= {"relation_label": trace.RELATION_LABEL[link.relation_type], "type_label": trace.TYPE_LABEL.get(p["type"], p["type"]),
              "other_label": o.label if o else None}
    return rep


# ---- SI-G: traceability engine (read side) --------------------------------------------------------------


@router.get("/api/projects/{project_id}/trace/graph")
@access.policy("project.view")
def get_graph(project_id: Hex, db: DB, type: ObjType, id: Annotated[str, Query(pattern=r"^[0-9a-f]{32}$")],  # noqa: A002
              depth: Annotated[int, Query(ge=1, le=3)] = 2, include_proposed: bool = False) -> dict:
    try:
        return trace_view.graph(db, project_id, type, id, depth=depth, include_proposed=include_proposed)
    except SIError as exc:
        raise _err(exc) from exc


@router.get("/api/projects/{project_id}/trace/matrix")
@access.policy("project.view")
def get_matrix(project_id: Hex, db: DB) -> dict:
    return trace_view.matrix(db, project_id)


@router.get("/api/projects/{project_id}/trace/proposals")
@access.policy("project.view")
def get_proposals(project_id: Hex, db: DB) -> list[dict]:
    return trace_view.proposals(db, project_id)


def _link_for(db, request: Request, link_id: str, perm: str):
    try:
        link = trace.get_link(db, link_id)
    except SIError as exc:
        raise _err(exc) from exc
    u = current_user(request)
    # the link's creator may remove their own link; otherwise the permission decides
    if not (perm == "link.delete" and link.created_by == u.username and access.can(db, u, "link.create", link.project_id)):
        access.require(db, request, perm, link.project_id)
    return link


@router.delete("/api/links/{link_id}", status_code=204)
@access.policy("link.delete")
def delete_link(link_id: Hex, db: DB, request: Request) -> None:
    link = _link_for(db, request, link_id, "link.delete")
    trace.delete_link(db, link)
    audit_request(db, request, "TRACE_LINK_DELETE", target_type="trace_link", target_id=link.id, project_id=link.project_id)


@router.post("/api/links/{link_id}/decision")
@access.policy("link.decide")
def decide_link(link_id: Hex, body: LinkDecision, db: DB, request: Request) -> dict:
    link = _link_for(db, request, link_id, "link.decide")
    try:
        trace.decide(db, link, approve=body.approve, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TRACE_LINK_CONFIRM" if body.approve else "TRACE_LINK_REJECT", target_type="trace_link", target_id=link.id,
                  project_id=link.project_id)
    return trace.link_out(link)

