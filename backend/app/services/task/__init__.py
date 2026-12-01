"""Task management (PHASE E): display statuses, overdue/duplicate detection, change history.

Stored status values are never rewritten (PHASE B decision 2). The spec's five statuses are
a display mapping:

    PENDING, UNKNOWN → TODO        IN_PROGRESS, DELAYED → IN_PROGRESS
    ON_HOLD → BLOCKED              DONE, COMPLETED → COMPLETED        CANCELLED → CANCELLED

Overdue = stored DELAYED, or due_date before today while still open (computed, not stored).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.models import ActionItem, ActionItemHistory, utcnow

DISPLAY = {
    "PENDING": "TODO", "UNKNOWN": "TODO", "IN_PROGRESS": "IN_PROGRESS", "DELAYED": "IN_PROGRESS",
    "ON_HOLD": "BLOCKED", "DONE": "COMPLETED", "COMPLETED": "COMPLETED", "CANCELLED": "CANCELLED",
}
DISPLAY_STATUSES = ("TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED")
# A display status chosen on the tasks screen → the stored value written.
STORE = {"TODO": "PENDING", "IN_PROGRESS": "IN_PROGRESS", "BLOCKED": "ON_HOLD", "COMPLETED": "COMPLETED", "CANCELLED": "CANCELLED"}
CLOSED = ("DONE", "COMPLETED", "CANCELLED")
PRIORITIES = ("LOW", "MEDIUM", "HIGH", "URGENT")
TRACKED = ("status", "assignee", "deadline", "due_date", "start_date", "priority", "blocked_reason", "task", "assignee_user_id")


def display_status(stored: str) -> str:
    return DISPLAY.get(stored, "TODO")


def is_open(stored: str) -> bool:
    return stored not in CLOSED


def is_overdue(a: ActionItem, today: date | None = None) -> bool:
    if not is_open(a.status):
        return False
    if a.status == "DELAYED":
        return True
    return a.due_date is not None and a.due_date < (today or date.today())


def _s(v: Any) -> str | None:
    return None if v is None else v.isoformat() if isinstance(v, date) else str(v)


def record_change(db: Session, a: ActionItem, field: str, old: Any, new: Any, *, by: str, source: str, evidence: str | None = None) -> None:
    """Adds a history row if the value really changed (caller commits)."""
    if _s(old) == _s(new):
        return
    db.add(ActionItemHistory(action_item_id=a.id, project_id=a.project_id, field=field, old_value=_s(old), new_value=_s(new),
                             changed_by=by, source=source, evidence=evidence))


def apply_changes(db: Session, a: ActionItem, changes: dict[str, Any], *, by: str, source: str, evidence: str | None = None) -> list[str]:
    """Sets fields and records history for each real change. Returns the changed field names (caller commits)."""
    changed = []
    for field, new in changes.items():
        if field not in TRACKED:
            raise ValueError(f"변경할 수 없는 항목입니다: {field}")
        old = getattr(a, field)
        if _s(old) == _s(new):
            continue
        record_change(db, a, field, old, new, by=by, source=source, evidence=evidence)
        setattr(a, field, new)
        changed.append(field)
    if changed:
        a.updated_at = utcnow()
    return changed
