"""Project Intelligence (PI-1): fill the new tables from what is already stored.

* continuity_findings  ← meeting_minutes.continuity (PHASE 8 analysis), mapped by
  app.intelligence.findings.map_continuity (origin MIGRATED). The JSON itself is left untouched.
* task_mentions        ← every existing action item (RAISED in its meeting) and its link to an earlier
  task (CONTINUED in the meeting that re-assigned it).

Insert-only and idempotent (INSERT OR IGNORE on the tables' unique keys). The tables themselves are
created by SQLAlchemy create_all before migrations run.
"""

import json
import uuid
from datetime import UTC, datetime

VERSION = 3
NAME = "project intelligence backfill (continuity findings, task mentions)"
# The first revision was applied to the working database (2026-11-25 16:19) before two guards were
# added (skip when the tables do not exist; drop references to deleted meetings). Neither changes the
# result on that database (its tables existed and it had no stored continuity), so that revision's
# checksum is accepted as equivalent. Applied migrations are otherwise never edited — fix forward.
PREVIOUS_CHECKSUMS = ("7fc782aab1eb3b8d28fa6d84924da82323712577b5b2c12a7eaf631d73d2287c",)


def upgrade(conn) -> None:
    from app.intelligence.findings import STATUS_KO, map_continuity  # noqa: PLC0415

    tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if not {"meetings", "meeting_minutes", "action_items", "continuity_findings", "task_mentions"} <= tables:
        return  # a database without these tables has nothing to copy (the app creates them before migrating)
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    rows = conn.exec_driver_sql(
        "SELECT mm.meeting_id, m.project_id, mm.continuity FROM meeting_minutes mm JOIN meetings m ON m.id = mm.meeting_id WHERE mm.continuity IS NOT NULL"
    ).fetchall()
    cols = ("id", "project_id", "meeting_id", "finding_key", "finding_type", "aspect", "target_type", "target_ref", "ref_meeting_id", "subject", "before",
            "after", "evidence", "timestamp", "origin", "proposal_key", "review_status", "note", "active", "created_at", "updated_at")
    sql = f"INSERT OR IGNORE INTO continuity_findings ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
    meetings = {r[0] for r in conn.exec_driver_sql("SELECT id FROM meetings").fetchall()}
    for meeting_id, project_id, raw in rows:
        cont = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(cont, dict):
            continue  # stored as JSON null
        for r in map_continuity(cont, meeting_id=meeting_id, project_id=project_id):
            r = r | {"id": uuid.uuid4().hex, "origin": "MIGRATED", "active": 1, "created_at": now, "updated_at": now,
                     "ref_meeting_id": r["ref_meeting_id"] if r["ref_meeting_id"] in meetings else None}  # earlier meeting may be deleted
            conn.exec_driver_sql(sql, tuple(r[c] for c in cols))

    tasks = conn.exec_driver_sql(
        "SELECT a.id, a.meeting_id, m.project_id, m.meeting_date, a.status, a.evidence, a.timestamp, a.related_action_item_id "
        "FROM action_items a JOIN meetings m ON m.id = a.meeting_id"
    ).fetchall()
    existing = {r[0] for r in conn.exec_driver_sql("SELECT id FROM action_items").fetchall()}
    msql = ("INSERT OR IGNORE INTO task_mentions (id, action_item_id, project_id, meeting_id, kind, status_text, evidence, timestamp, meeting_date, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    for tid, mid, pid, mdate, status, evidence, ts, related in tasks:
        ts = ts if ts and ts != "미확인" else None
        conn.exec_driver_sql(msql, (uuid.uuid4().hex, tid, pid, mid, "RAISED", STATUS_KO.get(status, status), evidence or None, ts, mdate, now))
        if related and related in existing:
            conn.exec_driver_sql(msql, (uuid.uuid4().hex, related, pid, mid, "CONTINUED", "다시 배정", evidence or None, ts, mdate, now))
