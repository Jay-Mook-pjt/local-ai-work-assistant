"""Per-project numbers (REQ-001, CR-001 …): the highest number ever issued in the project (deleted rows
included, so a number is never reused) + 1. Two users adding at the same moment hit the unique key;
the caller retries (see issue())."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def next_no(db: Session, model: Any, column: Any, project_id: str) -> int:
    return (db.scalar(select(func.max(column)).where(model.project_id == project_id)) or 0) + 1


def code(prefix: str, n: int) -> str:
    return f"{prefix}-{n:03d}"


def issue(db: Session, make: Callable[[], Any], tries: int = 3) -> Any:
    """make() builds and adds the row (with a fresh number); retried on a number clash."""
    for i in range(tries):
        try:
            row = make()
            db.flush()
            return row
        except IntegrityError:
            db.rollback()
            if i == tries - 1:
                raise
    raise RuntimeError("unreachable")
