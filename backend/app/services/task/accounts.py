"""Role-based workspace PHASE 4: which user account a meeting task belongs to (user decision D2, 2026-12-01).

1. `action_items.assignee_user_id` set by a PM / PL (task.edit) → that account ("ACCOUNT").
2. Otherwise the name from the minutes, when it equals the display name or user name of exactly ONE active member of
   the task's project → that member ("NAME", shown as "이름 기준"). Two members with the same name → no match.
3. Otherwise no account.

Rule 2 is evaluated when read; nothing is written to the database, so a later member change is reflected and no
existing value is ever overwritten.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionItem, ProjectMember, User

ACCOUNT, NAME = "ACCOUNT", "NAME"


def norm(name: str | None) -> str:
    return " ".join((name or "").split())


def member_index(db: Session, project_ids: set[str]) -> dict[str, dict[str, set[str]]]:
    """project id → normalised name → user ids of active members carrying that display name or user name."""
    idx: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    if not project_ids:
        return idx
    rows = db.execute(select(ProjectMember.project_id, User.id, User.display_name, User.username).join(User, User.id == ProjectMember.user_id)
                      .where(ProjectMember.project_id.in_(sorted(project_ids)), ProjectMember.left_at.is_(None), User.disabled.is_(False))).all()
    for pid, uid, dn, un in rows:
        for n in {norm(dn), norm(un)} - {""}:
            idx[pid][n].add(uid)
    return idx


def resolve(db: Session, tasks: list[ActionItem], idx: dict | None = None) -> dict[str, tuple[str | None, str | None]]:
    """task id → (user id, ACCOUNT | NAME) or (None, None)."""
    if idx is None:
        idx = member_index(db, {t.project_id for t in tasks if t.project_id and not t.assignee_user_id})
    out: dict[str, tuple[str | None, str | None]] = {}
    for t in tasks:
        if t.assignee_user_id:
            out[t.id] = (t.assignee_user_id, ACCOUNT)
            continue
        hit = idx.get(t.project_id or "", {}).get(norm(t.assignee), set()) if t.project_id else set()
        out[t.id] = (next(iter(hit)), NAME) if len(hit) == 1 else (None, None)
    return out


def is_active_member(db: Session, project_id: str | None, user_id: str) -> bool:
    if not project_id:
        return False
    return db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id,
                                                    ProjectMember.left_at.is_(None))) is not None


def is_assignee(task: ActionItem, user: User | None) -> bool:
    """May this user work on the task as its assignee (api.tasks, work detail)? The linked account; or, not linked, the
    name from the minutes equal to the user's own display name or user name (the rule from before PHASE 4)."""
    if user is None:
        return False
    if task.assignee_user_id:
        return task.assignee_user_id == user.id
    a = norm(task.assignee)
    return bool(a) and a in {n for n in (user.display_name, user.username) if n}
