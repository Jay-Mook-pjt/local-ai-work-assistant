"""PostgreSQL twin of 0003: the same backfill (continuity findings, task mentions), insert-only and idempotent
(ON CONFLICT DO NOTHING on the tables' unique keys)."""

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import text

import importlib.util as _ilu
from pathlib import Path as _P

_spec = _ilu.spec_from_file_location("_pg_common", _P(__file__).with_name("_common.py"))
_common = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_common)
tables = _common.tables

VERSION = 3


def upgrade(conn) -> None:
    from app.intelligence.findings import STATUS_KO, map_continuity  # noqa: PLC0415

    if not {"meetings", "meeting_minutes", "action_items", "continuity_findings", "task_mentions"} <= tables(conn):
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = conn.execute(text(
        "SELECT mm.meeting_id, m.project_id, mm.continuity FROM meeting_minutes mm JOIN meetings m ON m.id = mm.meeting_id WHERE mm.continuity IS NOT NULL"
    )).fetchall()
    cols = ("id", "project_id", "meeting_id", "finding_key", "finding_type", "aspect", "target_type", "target_ref", "ref_meeting_id", "subject", "before",
            "after", "evidence", "timestamp", "origin", "proposal_key", "review_status", "note", "active", "created_at", "updated_at")
    sql = text(f'INSERT INTO continuity_findings ({", ".join(chr(34) + c + chr(34) for c in cols)}) VALUES ({", ".join(":" + c for c in cols)}) ON CONFLICT DO NOTHING')
    meetings = {r[0] for r in conn.execute(text("SELECT id FROM meetings")).fetchall()}
    for meeting_id, project_id, raw in rows:
        cont = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(cont, dict):
            continue
        for r in map_continuity(cont, meeting_id=meeting_id, project_id=project_id):
            r = r | {"id": uuid.uuid4().hex, "origin": "MIGRATED", "active": True, "created_at": now, "updated_at": now,
                     "ref_meeting_id": r["ref_meeting_id"] if r["ref_meeting_id"] in meetings else None}
            conn.execute(sql, {c: r[c] for c in cols})

    tasks = conn.execute(text(
        "SELECT a.id, a.meeting_id, m.project_id, m.meeting_date, a.status, a.evidence, a.timestamp, a.related_action_item_id "
        "FROM action_items a JOIN meetings m ON m.id = a.meeting_id"
    )).fetchall()
    existing = {r[0] for r in conn.execute(text("SELECT id FROM action_items")).fetchall()}
    msql = text('INSERT INTO task_mentions (id, action_item_id, project_id, meeting_id, kind, status_text, evidence, "timestamp", meeting_date, created_at) '
                "VALUES (:i, :a, :p, :m, :k, :s, :e, :t, :d, :c) ON CONFLICT DO NOTHING")
    for tid, mid, pid, mdate, status, evidence, ts, related in tasks:
        ts = ts if ts and ts != "미확인" else None
        conn.execute(msql, {"i": uuid.uuid4().hex, "a": tid, "p": pid, "m": mid, "k": "RAISED", "s": STATUS_KO.get(status, status), "e": evidence or None,
                            "t": ts, "d": mdate, "c": now})
        if related and related in existing:
            conn.execute(msql, {"i": uuid.uuid4().hex, "a": related, "p": pid, "m": mid, "k": "CONTINUED", "s": "다시 배정", "e": evidence or None,
                                "t": ts, "d": mdate, "c": now})
