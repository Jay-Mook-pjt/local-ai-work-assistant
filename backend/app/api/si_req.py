"""SI-E API: requirements and change requests (+ link-target picker for traceability).

Permissions (app.core.access): req.edit / req.approve (PM·PL) / req.rollback (PM); cr.create (everyone in the
project), cr.edit / cr.impact (PM·PL), cr.approve (PM). The person who raised a change request may submit,
edit (while a draft) and withdraw it. Approvals are decided through /api/approvals with the kind's permission."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import EntityHistory
from app.agents import change_impact_agent, requirement_candidate_agent
from app.models import Meeting
from app.services.si import SIError, change, quality, requirement, trace

router = APIRouter(tags=["requirements"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
requirement.register_approval()
change.register_approval()

ReqStatus = Literal["DRAFT", "REVIEW", "APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED", "REJECTED", "DEFERRED"]
Category = Literal["FUNCTIONAL", "NON_FUNCTIONAL", "INTERFACE", "DATA", "SECURITY", "PERFORMANCE", "OTHER"]
Priority = Literal["HIGH", "MEDIUM", "LOW"]
CrType = Literal["SCOPE_ADD", "SCOPE_CHANGE", "SCOPE_REMOVE", "SCHEDULE", "TECHNICAL", "OTHER"]
CrStatus = Literal["DRAFT", "SUBMITTED", "ANALYZING", "REVIEW", "APPROVED", "REJECTED", "WITHDRAWN", "IMPLEMENTED"]
ImpactKind = Literal["MODIFY", "ADD", "REMOVE", "RETEST", "RESCHEDULE", "REVIEW"]
ObjType = Literal["REQUIREMENT", "CHANGE_REQUEST", "WBS", "TASK", "MEETING", "DECISION", "ISSUE", "DELIVERABLE", "TEST_CASE", "TEST_RESULT", "DEFECT", "DOCUMENT"]
HexId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


def _err(exc: SIError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _history(db, target_type: str, target_id: str) -> list[dict]:
    from sqlalchemy import select  # noqa: PLC0415

    rows = db.scalars(select(EntityHistory).where(EntityHistory.target_type == target_type, EntityHistory.target_id == target_id)
                      .order_by(EntityHistory.at.desc()).limit(300))
    return [{"id": h.id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value, "changed_by": h.changed_by, "source": h.source,
             "evidence": h.evidence, "at": h.at.isoformat()} for h in rows]


def _approval_out(r) -> dict | None:
    return {"id": r.id, "title": r.title, "requested_by": r.requested_by, "created_at": r.created_at.isoformat()} if r else None


# ---- link-target picker ---------------------------------------------------------------------------------


@router.get("/api/projects/{project_id}/trace/objects")
@access.policy("project.view")
def trace_objects(project_id: Hex, db: DB, type: ObjType, q: Annotated[str | None, Query(max_length=100)] = None) -> list[dict]:  # noqa: A002
    try:
        return trace.objects(db, project_id, type, q)
    except SIError as exc:
        raise _err(exc) from exc


# ---- requirements ---------------------------------------------------------------------------------------


class ReqFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=20000)
    acceptance_criteria: str | None = Field(default=None, max_length=10000)
    category: Category | None = None
    priority: Priority | None = None
    owner_user_id: HexId | None = None
    owner_name: str | None = Field(default=None, max_length=200)


class ReqIn(ReqFields):
    title: str = Field(min_length=1, max_length=300)
    source: Literal["MANUAL", "MEETING", "DOCUMENT", "CHANGE_REQUEST"] = "MANUAL"
    source_ref: dict[str, Any] | None = None


class ReqPatch(ReqFields):
    change_reason: str | None = Field(default=None, max_length=2000)
    change_request_id: HexId | None = None


class TransitionIn(BaseModel):
    to: str = Field(max_length=20)
    note: str | None = Field(default=None, max_length=2000)


def _values(body: BaseModel, drop: tuple[str, ...] = ()) -> dict:
    v = body.model_dump(exclude_unset=True)
    for k in drop:
        v.pop(k, None)
    for k in ("title", "category", "priority", "description"):
        if k in v and v[k] is None:
            v.pop(k)
    return v


def _req(db, request: Request, rid: str, perm: str):
    try:
        r = requirement.get(db, rid)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, r.project_id)
    return r


@router.get("/api/projects/{project_id}/requirements")
@access.policy("project.view")
def project_requirements(project_id: Hex, db: DB, status: ReqStatus | None = None, category: Category | None = None,
                         q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    return requirement.list_for(db, [project_id], status=status, category=category, q=q)


@router.get("/api/requirements")
@access.policy("login")
def all_requirements(db: DB, request: Request, status: ReqStatus | None = None, category: Category | None = None,
                     q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    vis = access.visible_project_ids(db, current_user(request))
    return requirement.list_for(db, None if vis is None else sorted(vis), status=status, category=category, q=q)


@router.post("/api/projects/{project_id}/requirements", status_code=201)
@access.policy("req.edit")
def post_requirement(project_id: Hex, body: ReqIn, db: DB, request: Request) -> dict:
    access.require(db, request, "req.edit", project_id)
    if body.source_ref is not None and len(str(body.source_ref)) > 2000:
        raise HTTPException(422, "출처 정보가 너무 깁니다.")
    try:
        r = requirement.create(db, project_id, _values(body), by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REQUIREMENT_CREATE", target_type="requirement", target_id=r.id, project_id=project_id, detail={"code": r.req_code})
    return requirement.out(db, r)


@router.get("/api/requirements/{rid}")
@access.policy("project.view")
def get_requirement(rid: Hex, db: DB, request: Request) -> dict:
    r = _req(db, request, rid, "project.view")
    u = current_user(request)
    verification = quality.verification(db, r)
    moves = []
    for (frm, to), (perm, note) in requirement.TRANSITIONS.items():
        if frm == r.status and access.can(db, u, perm, r.project_id):
            moves.append({"to": to, "label": requirement.STATUS_LABEL[to], "note_required": note or (to == "VERIFIED" and not verification["passed"])})
    pend = requirement.pending_approval(db, r)
    try:
        links = trace.links_of(db, r.project_id, "REQUIREMENT", r.id)
    except SIError:
        links = None
    return requirement.out(db, r) | {
        "versions": requirement.versions(db, r), "diff_from_approved": requirement.diff_from_approved(db, r), "history": _history(db, "REQUIREMENT", r.id),
        "pending_approval": _approval_out(pend), "transitions": moves,
        "can": {"edit": access.can(db, u, "req.edit", r.project_id), "approve": access.can(db, u, "req.approve", r.project_id),
                "request_approval": r.status == "REVIEW" and pend is None and access.can(db, u, "req.edit", r.project_id),
                "delete": r.status in ("DRAFT", "REJECTED") and access.can(db, u, "req.edit", r.project_id)},
        "links": links, "verification": verification,
    }


@router.patch("/api/requirements/{rid}")
@access.policy("req.edit")
def patch_requirement(rid: Hex, body: ReqPatch, db: DB, request: Request) -> dict:
    r = _req(db, request, rid, "req.edit")
    values = _values(body, drop=("change_reason", "change_request_id"))
    if body.change_request_id:
        try:
            cr = change.get(db, body.change_request_id)
        except SIError as exc:
            raise _err(exc) from exc
        if cr.project_id != r.project_id:
            raise HTTPException(422, "같은 프로젝트의 변경 요청만 지정할 수 있습니다.")
    try:
        requirement.update(db, r, values, by=actor(request), reason=body.change_reason, change_request_id=body.change_request_id)
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REQUIREMENT_UPDATE", target_type="requirement", target_id=r.id, project_id=r.project_id,
                  detail={"fields": sorted(values), "version": r.current_version, "status": r.status})
    return requirement.out(db, r)


@router.post("/api/requirements/{rid}/transition")
@access.policy("req.edit")
def requirement_transition(rid: Hex, body: TransitionIn, db: DB, request: Request) -> dict:
    r = _req(db, request, rid, "project.view")
    rule = requirement.transition_rule(r.status, body.to)
    access.require(db, request, rule[0] if rule else "req.edit", r.project_id)
    old = r.status
    try:
        requirement.transition(db, r, body.to, note=body.note, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REQUIREMENT_STATUS", target_type="requirement", target_id=r.id, project_id=r.project_id,
                  detail={"from": old, "to": body.to, "note": body.note})
    return requirement.out(db, r)


@router.post("/api/requirements/{rid}/request-approval", status_code=201)
@access.policy("req.edit")
def requirement_request_approval(rid: Hex, db: DB, request: Request) -> dict:
    r = _req(db, request, rid, "req.edit")
    try:
        req = requirement.request_approval(db, r, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    return {"approval_id": req.id}


@router.delete("/api/requirements/{rid}", status_code=204)
@access.policy("req.edit")
def delete_requirement(rid: Hex, db: DB, request: Request) -> None:
    r = _req(db, request, rid, "req.edit")
    try:
        requirement.delete(db, r, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REQUIREMENT_DELETE", target_type="requirement", target_id=r.id, project_id=r.project_id, detail={"code": r.req_code})


# ---- change requests ----------------------------------------------------------------------------------


class Target(BaseModel):
    type: ObjType
    id: HexId
    impact_kind: ImpactKind = "MODIFY"
    description: str | None = Field(default=None, max_length=2000)


class CrFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    cr_type: CrType | None = None
    reason: str | None = Field(default=None, max_length=10000)
    description: str | None = Field(default=None, max_length=20000)
    before_text: str | None = Field(default=None, max_length=10000)
    after_text: str | None = Field(default=None, max_length=10000)
    requester_name: str | None = Field(default=None, max_length=200)
    requested_at: date | None = None
    estimated_days: int | None = Field(default=None, ge=0, le=365)


class CrIn(CrFields):
    title: str = Field(min_length=1, max_length=300)
    cr_type: CrType = "SCOPE_CHANGE"
    targets: list[Target] = Field(default_factory=list, max_length=100)


class ImpactIn(BaseModel):
    target_type: ObjType
    target_id: HexId
    impact_kind: ImpactKind = "MODIFY"
    description: str = Field(default="", max_length=2000)


class ImpactPatch(BaseModel):
    status: Literal["CONFIRMED", "DISMISSED"]
    impact_kind: ImpactKind | None = None
    description: str | None = Field(default=None, max_length=2000)


def _cr(db, request: Request, cid: str, perm: str | None, *, requester_ok: bool = False):
    try:
        c = change.get(db, cid)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, "project.view", c.project_id)
    u = current_user(request)
    if perm and not (requester_ok and change.is_requester(c, u.username) and access.can(db, u, "cr.create", c.project_id)):
        access.require(db, request, perm, c.project_id)
    return c


@router.get("/api/projects/{project_id}/change-requests")
@access.policy("project.view")
def project_crs(project_id: Hex, db: DB, status: CrStatus | None = None, q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    return change.list_for(db, [project_id], status=status, q=q)


@router.get("/api/change-requests")
@access.policy("login")
def all_crs(db: DB, request: Request, status: CrStatus | None = None, q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    vis = access.visible_project_ids(db, current_user(request))
    return change.list_for(db, None if vis is None else sorted(vis), status=status, q=q)


@router.post("/api/projects/{project_id}/change-requests", status_code=201)
@access.policy("cr.create")
def post_cr(project_id: Hex, body: CrIn, db: DB, request: Request) -> dict:
    access.require(db, request, "cr.create", project_id)
    u = current_user(request)
    try:
        c = change.create(db, project_id, _values(body, drop=("targets",)) | ({"requester_name": u.display_name or u.username} if not body.requester_name else {}),
                          targets=[t.model_dump() for t in body.targets], by=actor(request), user_id=u.id)
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_REQUEST_CREATE", target_type="change_request", target_id=c.id, project_id=project_id, detail={"code": c.cr_code})
    return change.out(c)


@router.get("/api/change-requests/{cid}")
@access.policy("project.view")
def get_cr(cid: Hex, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, None)
    u = current_user(request)
    mine = change.is_requester(c, u.username)
    moves = []
    for (frm, to), (perm, note, requester) in change.TRANSITIONS.items():
        if frm == c.status and (access.can(db, u, perm, c.project_id) or (requester and mine)):
            moves.append({"to": to, "label": change.STATUS_LABEL[to], "note_required": note})
    pend = change.pending_approval(db, c)
    impact = access.can(db, u, "cr.impact", c.project_id)
    job = change_impact_agent.latest_job(db, c)
    return change.out(c) | {
        "ai_job": _job_out(job),
        "impacts": change.impacts_out(db, c), "schedule": change.schedule_effect(db, c), "follow_ups": change.follow_ups(db, c),
        "history": _history(db, "CHANGE_REQUEST", c.id), "pending_approval": _approval_out(pend), "transitions": moves,
        "can": {"edit": c.status in change.OPEN and (access.can(db, u, "cr.edit", c.project_id) or (mine and c.status == "DRAFT")),
                "impact": impact and c.status in change.OPEN, "analyse": impact and c.status in ("SUBMITTED", "REVIEW"),
                "request_approval": c.status == "REVIEW" and pend is None and access.can(db, u, "cr.edit", c.project_id),
                "approve": access.can(db, u, "cr.approve", c.project_id)},
    }


@router.patch("/api/change-requests/{cid}")
@access.policy("cr.edit")
def patch_cr(cid: Hex, body: CrFields, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, "cr.edit", requester_ok=True)
    u = current_user(request)
    if not access.can(db, u, "cr.edit", c.project_id) and c.status != "DRAFT":
        access.require(db, request, "cr.edit", c.project_id)  # a requester edits only their draft
    v = _values(body)
    try:
        change.update(db, c, v, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_REQUEST_UPDATE", target_type="change_request", target_id=c.id, project_id=c.project_id, detail={"fields": sorted(v)})
    return change.out(c)


@router.post("/api/change-requests/{cid}/transition")
@access.policy("cr.edit")
def cr_transition(cid: Hex, body: TransitionIn, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, None)
    rule = change.transition_rule(c.status, body.to)
    u = current_user(request)
    if not (rule and rule[2] and change.is_requester(c, u.username)):
        access.require(db, request, rule[0] if rule else "cr.edit", c.project_id)
    old = c.status
    try:
        change.transition(db, c, body.to, note=body.note, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_REQUEST_STATUS", target_type="change_request", target_id=c.id, project_id=c.project_id,
                  detail={"from": old, "to": body.to, "note": body.note})
    return change.out(c)


@router.post("/api/change-requests/{cid}/analyze")
@access.policy("cr.impact")
def cr_analyse(cid: Hex, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, "cr.impact")
    try:
        res = change.analyse(db, c, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_IMPACT_ANALYSIS", target_type="change_request", target_id=c.id, project_id=c.project_id, detail=res)
    return res


@router.post("/api/change-requests/{cid}/impacts", status_code=201)
@access.policy("cr.impact")
def cr_add_impact(cid: Hex, body: ImpactIn, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, "cr.impact")
    try:
        i = change.add_impact(db, c, type_=body.target_type, oid=body.target_id, kind=body.impact_kind, description=body.description, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_IMPACT_ADD", target_type="change_impact", target_id=i.id, project_id=c.project_id,
                  detail={"target": f"{i.target_type}:{i.target_id}", "kind": i.impact_kind})
    return {"id": i.id}


@router.patch("/api/change-impacts/{iid}")
@access.policy("cr.impact")
def cr_decide_impact(iid: Hex, body: ImpactPatch, db: DB, request: Request) -> dict:
    try:
        i = change.get_impact(db, iid)
        c = change.get(db, i.change_request_id)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, "cr.impact", c.project_id)
    try:
        change.decide_impact(db, c, i, status=body.status, kind=body.impact_kind, description=body.description, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_IMPACT_" + body.status, target_type="change_impact", target_id=i.id, project_id=c.project_id,
                  detail={"target": f"{i.target_type}:{i.target_id}", "origin": i.origin})
    return {"id": i.id, "status": i.status}


@router.post("/api/change-requests/{cid}/request-approval", status_code=201)
@access.policy("cr.edit")
def cr_request_approval(cid: Hex, db: DB, request: Request) -> dict:
    c = _cr(db, request, cid, "cr.edit")
    try:
        req = change.request_approval(db, c, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    return {"approval_id": req.id}


# ---- SI-H: AI suggestions ---------------------------------------------------------------------------------


def _job_out(job) -> dict | None:
    if job is None:
        return None
    return {"id": job.id, "status": job.status, "progress": job.progress, "message": job.message, "error": job.error, "result": job.result,
            "created_at": job.created_at.isoformat()}


@router.post("/api/change-requests/{cid}/analyze-ai", status_code=202)
@access.policy("cr.impact")
def cr_analyse_ai(cid: Hex, db: DB, request: Request) -> dict:
    """Queues the local-LLM impact suggestions (stored as PROPOSED impacts, origin AI)."""
    c = _cr(db, request, cid, "cr.impact")
    try:
        job = change_impact_agent.enqueue(db, c, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "CHANGE_IMPACT_AI", target_type="change_request", target_id=c.id, project_id=c.project_id, detail={"job_id": job.id})
    return {"job_id": job.id, "status": job.status}


def _meeting(db, request: Request, mid: str, perms: tuple[str, ...]) -> Meeting:
    m = db.get(Meeting, mid)
    if m is None:
        raise HTTPException(404, "회의를 찾을 수 없습니다.")
    if not m.project_id:  # SI-K: someone else's meeting without a project is answered like a missing one
        access.require_on(db, request, "project.view", None, m.created_by, not_found="회의를 찾을 수 없습니다.", target=("meeting", m.id))
        raise HTTPException(409, "프로젝트에 연결된 회의만 요구사항·변경 요청 후보를 찾을 수 있습니다.")
    u = current_user(request)
    if not any(access.can(db, u, p, m.project_id) for p in perms):
        access.require(db, request, perms[0], m.project_id)
    return m


@router.get("/api/meetings/{mid}/candidates")
@access.policy("project.view")
def meeting_candidates(mid: Hex, db: DB, request: Request) -> dict:
    m = _meeting(db, request, mid, ("project.view",))
    u = current_user(request)
    job = requirement_candidate_agent.latest_job(db, m)
    return {"meeting_id": m.id, "project_id": m.project_id,
            "candidates": [requirement_candidate_agent.out(a) for a in requirement_candidate_agent.candidates_of(db, m)],
            "job": _job_out(job),
            "can": {"run": access.can(db, u, "req.edit", m.project_id) or access.can(db, u, "cr.edit", m.project_id),
                    "decide_requirement": access.can(db, u, "req.edit", m.project_id), "decide_change": access.can(db, u, "cr.edit", m.project_id)}}


@router.post("/api/meetings/{mid}/candidates", status_code=202)
@access.policy("req.edit")
def run_meeting_candidates(mid: Hex, db: DB, request: Request) -> dict:
    m = _meeting(db, request, mid, ("req.edit", "cr.edit"))
    try:
        job = requirement_candidate_agent.enqueue(db, m, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "MEETING_CANDIDATES_AI", target_type="meeting", target_id=m.id, project_id=m.project_id, detail={"job_id": job.id})
    return {"job_id": job.id, "status": job.status}
