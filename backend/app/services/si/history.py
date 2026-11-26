"""Field-level change history for the SI objects (entity_history). The caller commits."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EntityHistory


def _s(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def record(db: Session, *, project_id: str | None, target_type: str, target_id: str, field: str, old: Any, new: Any, by: str,
           source: str = "USER", evidence: str | None = None) -> EntityHistory | None:
    """Adds one row when the value really changed (None and '' are the same 'empty')."""
    o, n = _s(old), _s(new)
    if (o or None) == (n or None):
        return None
    row = EntityHistory(project_id=project_id, target_type=target_type, target_id=target_id, field=field, old_value=o, new_value=n,
                        changed_by=by, source=source, evidence=evidence)
    db.add(row)
    return row


def record_changes(db: Session, obj: Any, values: dict[str, Any], *, project_id: str | None, target_type: str, by: str, source: str = "USER") -> list[str]:
    """Applies `values` to `obj`, recording every field that changed. Returns the changed field names."""
    changed = []
    for k, v in values.items():
        old = getattr(obj, k)
        if record(db, project_id=project_id, target_type=target_type, target_id=obj.id, field=k, old=old, new=v, by=by, source=source):
            changed.append(k)
        setattr(obj, k, v)
    return changed


def of(db: Session, target_type: str, target_id: str, limit: int = 200) -> list[EntityHistory]:
    return list(db.scalars(select(EntityHistory).where(EntityHistory.target_type == target_type, EntityHistory.target_id == target_id)
                           .order_by(EntityHistory.at.desc()).limit(limit)))
