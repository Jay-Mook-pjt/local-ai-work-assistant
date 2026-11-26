"""SI-C: project access baseline.

* users.role (column added by _add_missing_columns) — every existing user becomes ADMIN. Until SI-C
  every logged-in user could do everything, so this keeps their access exactly as it was.
* project_members — every existing user becomes PM of every existing project, so no project disappears
  from anyone's list once membership starts to decide visibility.

Insert/fill-NULL only (nothing existing is overwritten or deleted); idempotent.
"""

import uuid
from datetime import UTC, datetime

VERSION = 4
NAME = "project access baseline (existing users → ADMIN, PM of existing projects)"


def upgrade(conn) -> None:
    tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if not {"users", "projects", "project_members"} <= tables:
        return
    cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(users)").fetchall()}
    if "role" not in cols:
        return
    conn.exec_driver_sql("UPDATE users SET role = 'ADMIN' WHERE role IS NULL")
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    users = [r[0] for r in conn.exec_driver_sql("SELECT id FROM users").fetchall()]
    projects = [r[0] for r in conn.exec_driver_sql("SELECT id FROM projects").fetchall()]
    for pid in projects:
        for uid in users:
            conn.exec_driver_sql(
                "INSERT OR IGNORE INTO project_members (id, project_id, user_id, project_role, responsibility, joined_at, left_at) VALUES (?, ?, ?, 'PM', NULL, ?, NULL)",
                (uuid.uuid4().hex, pid, uid, now),
            )
