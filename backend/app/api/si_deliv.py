"""SI-F API: deliverable types, deliverables, file versions, status, approval, gaps (missing / overdue).

Permissions: deliv.edit (PM·PL) registers and manages; anyone in the project may add a file version
(deliv.upload); the author / reviewer named on a deliverable may move it as TRANSITIONS allows; the named
approver or a PM decides the approval (through /api/approvals)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Path, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB
from app.config import get_settings
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import DeliverableType, EntityHistory, ProjectPhase
from app.services.si import SIError, deliverable

router = APIRouter(tags=["deliverables"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
HexId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Status = Literal["PLANNED", "WRITING", "REVIEW", "APPROVED", "SUBMITTED", "REJECTED"]
deliverable.register_approval()


def _err(exc: SIError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _single(db, d) -> dict:
    types = {t.id: t for t in db.scalars(select(DeliverableType).where(DeliverableType.id == d.type_id))}
    names = deliverable._names(db, {getattr(d, f"{p}_user_id") for p in deliverable.PEOPLE} - {None})  # noqa: SLF001
    ph = db.get(ProjectPhase, d.phase_id) if d.phase_id else None
    return deliverable.out(d, types, names, {ph.id: ph.name} if ph else {}, date.today())


def _load(db, request: Request, did: str, perm: str = "project.view"):
    try:
        d = deliverable.get(db, did)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, d.project_id)
    return d


# ---- types ----------------------------------------------------------------------------------------------


class TypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    default_phase: str | None = Field(default=None, max_length=100)
    required: bool = False


@router.get("/api/projects/{project_id}/deliverable-types")
@access.policy("project.view")
def project_types(project_id: Hex, db: DB) -> list[dict]:
    return [deliverable.type_out(t) for t in deliverable.types_for(db, project_id)]


@router.post("/api/projects/{project_id}/deliverable-types", status_code=201)
@access.policy("deliv.edit")
def post_type(project_id: Hex, body: TypeIn, db: DB, request: Request) -> dict:
    access.require(db, request, "deliv.edit", project_id)
    try:
        t = deliverable.add_type(db, project_id, name=body.name, default_phase=body.default_phase, required=body.required, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELIVERABLE_TYPE_ADD", target_type="deliverable_type", target_id=t.id, project_id=project_id, detail={"name": t.name})
    return deliverable.type_out(t)


# ---- deliverables -----------------------------------------------------------------------------------------


class DelivFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    type_id: HexId | None = None
    phase_id: HexId | None = None
    due_date: date | None = None
    required: bool | None = None
    author_user_id: HexId | None = None
    author_name: str | None = Field(default=None, max_length=200)
    reviewer_user_id: HexId | None = None
    reviewer_name: str | None = Field(default=None, max_length=200)
    approver_user_id: HexId | None = None
    approver_name: str | None = Field(default=None, max_length=200)


class DelivIn(DelivFields):
    title: str = Field(min_length=1, max_length=300)
    type_id: HexId


class TransitionIn(BaseModel):
    to: str = Field(max_length=20)
    note: str | None = Field(default=None, max_length=2000)
    submitted_at: date | None = None
    submitted_to: str | None = Field(default=None, max_length=200)


def _values(body: BaseModel) -> dict:
    v = body.model_dump(exclude_unset=True)
    for k in ("title", "type_id", "required"):
        if k in v and v[k] is None:
            v.pop(k)
    return v


@router.get("/api/projects/{project_id}/deliverables")
@access.policy("project.view")
def project_deliverables(project_id: Hex, db: DB, status: Status | None = None, type_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
                         q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    return deliverable.list_for(db, [project_id], status=status, type_id=type_id, q=q)


@router.get("/api/deliverables")
@access.policy("login")
def all_deliverables(db: DB, request: Request, status: Status | None = None, q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    vis = access.visible_project_ids(db, current_user(request))
    return deliverable.list_for(db, None if vis is None else sorted(vis), status=status, q=q)


@router.get("/api/projects/{project_id}/deliverables/gaps")
@access.policy("project.view")
def project_gaps(project_id: Hex, db: DB) -> dict:
    return deliverable.gaps(db, project_id)


@router.post("/api/projects/{project_id}/deliverables", status_code=201)
@access.policy("deliv.edit")
def post_deliverable(project_id: Hex, body: DelivIn, db: DB, request: Request) -> dict:
    access.require(db, request, "deliv.edit", project_id)
    try:
        d = deliverable.create(db, project_id, _values(body), by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELIVERABLE_CREATE", target_type="deliverable", target_id=d.id, project_id=project_id, detail={"title": d.title})
    return _single(db, d)


@router.get("/api/deliverables/{did}")
@access.policy("project.view")
def get_deliverable(did: Hex, db: DB, request: Request) -> dict:
    d = _load(db, request, did)
    u = current_user(request)
    roles = deliverable.role_of(d, u)
    edit = access.can(db, u, "deliv.edit", d.project_id)
    moves = []
    for (frm, to), (who, note) in deliverable.TRANSITIONS.items():
        if frm != d.status:
            continue
        ok = edit if to != "REJECTED" else access.can(db, u, "deliv.approve", d.project_id)
        ok = ok or bool(roles & set(who))
        if ok:
            moves.append({"to": to, "label": deliverable.STATUS_LABEL[to], "note_required": note})
    pend = deliverable.pending_approval(db, d)
    hist = db.scalars(select(EntityHistory).where(EntityHistory.target_type == "DELIVERABLE", EntityHistory.target_id == d.id).order_by(EntityHistory.at.desc()).limit(300))
    approver = "approver" in roles or access.can(db, u, "deliv.approve", d.project_id)
    return _single(db, d) | {
        "versions": deliverable.versions(db, d), "transitions": moves, "roles": sorted(roles),
        "pending_approval": {"id": pend.id, "title": pend.title, "requested_by": pend.requested_by, "created_at": pend.created_at.isoformat()} if pend else None,
        "can": {"edit": edit, "upload": access.can(db, u, "deliv.upload", d.project_id), "approve": approver,
                "request_approval": d.status == "REVIEW" and pend is None and (edit or bool(roles & {"author", "reviewer"})),
                "delete": edit and d.status not in deliverable.DONE},
        "history": [{"id": h.id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value, "changed_by": h.changed_by, "source": h.source,
                     "evidence": h.evidence, "at": h.at.isoformat()} for h in hist],
    }


@router.patch("/api/deliverables/{did}")
@access.policy("deliv.edit")
def patch_deliverable(did: Hex, body: DelivFields, db: DB, request: Request) -> dict:
    d = _load(db, request, did, "deliv.edit")
    v = _values(body)
    try:
        deliverable.update(db, d, v, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELIVERABLE_UPDATE", target_type="deliverable", target_id=d.id, project_id=d.project_id, detail={"fields": sorted(v)})
    return _single(db, d)


@router.delete("/api/deliverables/{did}", status_code=204)
@access.policy("deliv.edit")
def delete_deliverable(did: Hex, db: DB, request: Request) -> None:
    d = _load(db, request, did, "deliv.edit")
    try:
        deliverable.delete(db, d, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELIVERABLE_DELETE", target_type="deliverable", target_id=d.id, project_id=d.project_id, detail={"title": d.title})


@router.post("/api/deliverables/{did}/transition")
@access.policy("deliv.edit")
def deliverable_transition(did: Hex, body: TransitionIn, db: DB, request: Request) -> dict:
    d = _load(db, request, did)
    u = current_user(request)
    rule = deliverable.transition_rule(d.status, body.to)
    roles = deliverable.role_of(d, u)
    if body.to == "REJECTED":
        allowed = "approver" in roles or access.can(db, u, "deliv.approve", d.project_id)
        perm = "deliv.approve"
    else:
        allowed = access.can(db, u, "deliv.edit", d.project_id) or bool(rule and roles & set(rule[0]))
        perm = "deliv.edit"
    if not allowed:
        access.require(db, request, perm, d.project_id)
    old = d.status
    try:
        deliverable.transition(db, d, body.to, note=body.note, by=actor(request), submitted_at=body.submitted_at, submitted_to=body.submitted_to)
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELIVERABLE_STATUS", target_type="deliverable", target_id=d.id, project_id=d.project_id,
                  detail={"from": old, "to": body.to, "note": body.note})
    return _single(db, d)


@router.post("/api/deliverables/{did}/versions", status_code=201)
@access.policy("deliv.upload")
def post_version(did: Hex, db: DB, request: Request, file: UploadFile | None = File(default=None),
                 document_id: Annotated[str | None, Form(pattern=r"^[0-9a-f]{32}$")] = None,
                 note: Annotated[str | None, Form(max_length=2000)] = None) -> dict:
    d = _load(db, request, did, "deliv.upload")
    if file is not None:
        limit = get_settings().max_document_mb * 1024 * 1024
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limit + 1024 * 1024:
            raise HTTPException(413, f"파일 크기가 {get_settings().max_document_mb}MB를 초과합니다.")
    try:
        v = deliverable.add_version(db, d, stream=file.file if file else None, filename=file.filename if file else None,
                                    content_type=file.content_type if file else None, document_id=document_id, note=note, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    finally:
        if file is not None:
            file.file.close()
    audit_request(db, request, "DELIVERABLE_VERSION", target_type="deliverable", target_id=d.id, project_id=d.project_id,
                  detail={"version": v.version, "document_id": v.knowledge_document_id})
    return {"version": v.version, "document_id": v.knowledge_document_id, "status": d.status}


@router.post("/api/deliverables/{did}/request-approval", status_code=201)
@access.policy("deliv.edit")
def deliverable_request_approval(did: Hex, db: DB, request: Request) -> dict:
    d = _load(db, request, did)
    u = current_user(request)
    if not (access.can(db, u, "deliv.edit", d.project_id) or deliverable.role_of(d, u) & {"author", "reviewer"}):
        access.require(db, request, "deliv.edit", d.project_id)
    try:
        req = deliverable.request_approval(db, d, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    return {"approval_id": req.id}

