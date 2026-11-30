"""Approval requests and audit log (PHASE C)."""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DB
from app.core import access, approvals, audit
from app.core.security import actor, client_ip, current_user

router = APIRouter(prefix="/api", tags=["governance"])
ReqId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    project_id: str | None
    target_type: str | None
    target_id: str | None
    title: str
    proposed: dict[str, Any]
    evidence: dict[str, Any] | None
    status: str
    requested_by: str
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    decision_note: str | None


class DecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    edits: dict[str, Any] | None = None  # user's corrections applied together with the approval


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    at: datetime
    actor: str
    action: str
    target_type: str | None
    target_id: str | None
    project_id: str | None
    detail: dict[str, Any] | None
    ip: str | None


@router.get("/approvals", response_model=list[ApprovalOut])
@access.policy("login")
def list_approvals(
    db: DB,
    request: Request,
    status: Annotated[Literal["PENDING", "APPROVED", "REJECTED", "STALE"] | None, Query()] = None,
    project_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
    kind: Annotated[str | None, Query(max_length=40)] = None,
) -> list[ApprovalOut]:
    vis = access.Visible(db, current_user(request))  # SI-D: requests of invisible projects are not listed; SI-K: nor others' requests without a project
    return [ApprovalOut.model_validate(r) for r in approvals.list_requests(db, status=status, project_id=project_id, kind=kind)
            if vis.project_ok(r.project_id, _owner(db, r))]


def _owner(db, req) -> str | None:
    """A request without a project belongs to its meeting's registrant (meeting-based proposals), else to nobody but ADMIN."""
    from app.models import Meeting  # noqa: PLC0415

    if req.target_type == "meeting" and req.target_id and (m := db.get(Meeting, req.target_id)) is not None:
        return m.created_by
    return None


def _decide(db, request: Request, req_id: str, approve: bool, body: DecisionIn) -> ApprovalOut:
    from app.models import ApprovalRequest  # noqa: PLC0415

    req = db.get(ApprovalRequest, req_id)
    if req is not None and not req.project_id:  # SI-K: ADMIN, or the registrant of the meeting it came from
        access.require_on(db, request, "project.view", None, _owner(db, req), not_found="승인 요청을 찾을 수 없습니다.", target=("approval_request", req.id))
    if req is not None and req.project_id:  # SI-D: only a user with the kind's permission in that project decides
        h = approvals.HANDLERS.get(req.kind)
        named = h is not None and h.can_decide is not None and access.can(db, current_user(request), "project.view", req.project_id) \
            and h.can_decide(db, current_user(request), req)
        if not named:
            access.require(db, request, (h.permission if h and h.permission else "project.view"), req.project_id)
    try:
        r = approvals.decide(db, req_id, approve=approve, user=actor(request), note=body.note, edits=body.edits, ip=client_ip(request))
    except approvals.ApprovalError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return ApprovalOut.model_validate(r)


@router.post("/approvals/{req_id}/approve", response_model=ApprovalOut)
@access.policy("project.view")
def approve(req_id: ReqId, db: DB, request: Request, body: DecisionIn | None = None) -> ApprovalOut:
    return _decide(db, request, req_id, True, body or DecisionIn())


@router.post("/approvals/{req_id}/reject", response_model=ApprovalOut)
@access.policy("project.view")
def reject(req_id: ReqId, db: DB, request: Request, body: DecisionIn | None = None) -> ApprovalOut:
    return _decide(db, request, req_id, False, body or DecisionIn())


@router.get("/audit-logs", response_model=list[AuditOut])
@access.policy("admin")
def audit_logs(
    db: DB,
    action: Annotated[str | None, Query(max_length=40)] = None,
    target_type: Annotated[str | None, Query(max_length=40)] = None,
    target_id: Annotated[str | None, Query(max_length=64)] = None,
    project_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[AuditOut]:
    """Read-only: there is no API to change or delete audit entries."""
    return [AuditOut.model_validate(a) for a in audit.query(db, action=action, target_type=target_type, target_id=target_id, project_id=project_id, limit=limit)]
