"""Audit log (PHASE C): who did what to which record, when, from where. Append-only."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog

log = logging.getLogger("audit")


def record(
    db: Session,
    action: str,
    *,
    actor: str = "system",
    target_type: str | None = None,
    target_id: str | None = None,
    project_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    """Writes one audit entry in its own commit (an audit write must not depend on the caller's transaction)."""
    row = AuditLog(actor=actor, action=action, target_type=target_type, target_id=target_id, project_id=project_id, detail=detail, ip=ip)
    db.add(row)
    db.commit()
    log.info("%s %s %s:%s %s", actor, action, target_type, target_id, detail or "")
    return row


def query(db: Session, *, action: str | None = None, target_type: str | None = None, target_id: str | None = None, project_id: str | None = None,
          limit: int = 200) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.at.desc()).limit(limit)
    for col, val in ((AuditLog.action, action), (AuditLog.target_type, target_type), (AuditLog.target_id, target_id), (AuditLog.project_id, project_id)):
        if val:
            stmt = stmt.where(col == val)
    return list(db.scalars(stmt))
