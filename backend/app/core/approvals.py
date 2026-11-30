"""Approval requests (PHASE C): proposed change → user approves/rejects → service applies → audit.

A feature registers a handler for its `kind`:
    register("TASK_STATUS", Handler(fingerprint=..., apply=...))
`fingerprint(db, req)` describes the target's current state; if it differs from the one
saved when the request was created, approval is refused as STALE (the target changed
in the meantime). Nothing is applied without an explicit approve call.

The existing PHASE 8 memory proposals and the e-mail content_hash confirmation keep
their own (equivalent) flows.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.models import ApprovalRequest, utcnow


class ApprovalError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class Handler:
    apply: Callable[[Session, ApprovalRequest, dict | None], None]  # (db, request, user edits) — must not commit
    fingerprint: Callable[[Session, ApprovalRequest], Any] | None = None
    permission: str | None = None  # SI-D: project permission (app.core.access) needed to decide a request of this kind
    # SI-F: who else may decide THIS request (e.g. the deliverable's named approver) besides holders of `permission`
    can_decide: Callable[[Session, Any, ApprovalRequest], bool] | None = None


HANDLERS: dict[str, Handler] = {}


def register(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


def _fp(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def create(db: Session, kind: str, *, title: str, proposed: dict, project_id: str | None = None, target_type: str | None = None,
           target_id: str | None = None, evidence: dict | None = None, requested_by: str = "ai") -> ApprovalRequest:
    if kind not in HANDLERS:
        raise ApprovalError(f"등록되지 않은 승인 종류입니다: {kind}")
    req = ApprovalRequest(kind=kind, title=title[:300], proposed=proposed, project_id=project_id, target_type=target_type, target_id=target_id,
                          evidence=evidence, requested_by=requested_by)
    h = HANDLERS[kind]
    if h.fingerprint:
        req.target_fingerprint = _fp(h.fingerprint(db, req))
    db.add(req)
    db.commit()
    audit.record(db, "APPROVAL_REQUESTED", actor=requested_by, target_type="approval_request", target_id=req.id, project_id=project_id,
                 detail={"kind": kind, "title": req.title})
    return req


def _no_self_approval(db: Session) -> bool:
    from app.core import access  # noqa: PLC0415

    return access.approval_policy(db)["no_self_approval"]


def list_requests(db: Session, *, status: str | None = None, project_id: str | None = None, kind: str | None = None, limit: int = 200) -> list[ApprovalRequest]:
    stmt = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).limit(limit)
    for col, val in ((ApprovalRequest.status, status), (ApprovalRequest.project_id, project_id), (ApprovalRequest.kind, kind)):
        if val:
            stmt = stmt.where(col == val)
    return list(db.scalars(stmt))


def decide(db: Session, request_id: str, *, approve: bool, user: str, note: str | None = None, edits: dict | None = None, ip: str | None = None) -> ApprovalRequest:
    req = db.get(ApprovalRequest, request_id)
    if req is None:
        raise ApprovalError("승인 요청을 찾을 수 없습니다.", 404)
    if req.status != "PENDING":
        raise ApprovalError(f"이미 처리된 요청입니다 ({req.status}).", 409)
    h = HANDLERS.get(req.kind)
    if h is None:
        raise ApprovalError(f"처리기가 없는 승인 종류입니다: {req.kind}", 409)
    if approve and req.requested_by == user and _no_self_approval(db):  # SI-K approval policy
        raise ApprovalError("승인 정책에 따라 요청한 사람은 자기 요청을 승인할 수 없습니다. 다른 승인자에게 요청하세요.", 403)
    if approve:
        if h.fingerprint and req.target_fingerprint and _fp(h.fingerprint(db, req)) != req.target_fingerprint:
            req.status, req.decided_at, req.decided_by = "STALE", utcnow(), user
            db.commit()
            audit.record(db, "APPROVAL_STALE", actor=user, target_type="approval_request", target_id=req.id, project_id=req.project_id, ip=ip)
            raise ApprovalError("요청 이후 대상이 바뀌어 승인할 수 없습니다. 새로 확인하세요.", 409)
        req.decided_by, req.decision_note = user, note  # the handler may record who approved (SI-E)
        try:
            h.apply(db, req, edits)
        except ApprovalError:
            db.rollback()
            raise
        req.status = "APPROVED"
    else:
        req.status = "REJECTED"
    req.decided_at, req.decided_by, req.decision_note = utcnow(), user, note
    db.commit()
    audit.record(db, "APPROVE" if approve else "REJECT", actor=user, target_type="approval_request", target_id=req.id, project_id=req.project_id,
                 detail={"kind": req.kind, "title": req.title, "edits": edits, "note": note}, ip=ip)
    return req
