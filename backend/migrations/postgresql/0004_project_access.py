"""PostgreSQL twin of 0004: existing users → ADMIN (only where role is NULL), each existing user PM of each
existing project. Insert / fill-NULL only; idempotent."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import text

import importlib.util as _ilu
from pathlib import Path as _P

_spec = _ilu.spec_from_file_location("_pg_common", _P(__file__).with_name("_common.py"))
_common = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_common)
columns = _common.columns
tables = _common.tables

VERSION = 4


def upgrade(conn) -> None:
    if not {"users", "projects", "project_members"} <= tables(conn) or "role" not in columns(conn, "users"):
        return
    conn.execute(text("UPDATE users SET role = 'ADMIN' WHERE role IS NULL"))
    now = datetime.now(UTC).replace(tzinfo=None)
    users = [r[0] for r in conn.execute(text("SELECT id FROM users")).fetchall()]
    projects = [r[0] for r in conn.execute(text("SELECT id FROM projects")).fetchall()]
    sql = text("INSERT INTO project_members (id, project_id, user_id, project_role, responsibility, joined_at, left_at) "
               "VALUES (:i, :p, :u, 'PM', NULL, :t, NULL) ON CONFLICT DO NOTHING")
    for pid in projects:
        for uid in users:
            conn.execute(sql, {"i": uuid.uuid4().hex, "p": pid, "u": uid, "t": now})
