"""PostgreSQL twin of 0005: the 13 common deliverable types (same fixed ids as the SQLite migration)."""

from datetime import UTC, datetime

from sqlalchemy import text

import importlib.util as _ilu
from pathlib import Path as _P

_spec = _ilu.spec_from_file_location("_pg_common", _P(__file__).with_name("_common.py"))
_common = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_common)
original = _common.original
tables = _common.tables

VERSION = 5


def upgrade(conn) -> None:
    if "deliverable_types" not in tables(conn):
        return
    o = original(5)
    now = datetime.now(UTC).replace(tzinfo=None)
    sql = text("INSERT INTO deliverable_types (id, project_id, code, name, default_phase, required_default, seq, active, created_at) "
               "VALUES (:i, NULL, :c, :n, :ph, :r, :s, TRUE, :t) ON CONFLICT DO NOTHING")
    for seq, (code, name, phase, required) in enumerate(o.TYPES, start=1):
        conn.execute(sql, {"i": o.type_id(code), "c": code, "n": name, "ph": phase, "r": bool(required), "s": seq, "t": now})
