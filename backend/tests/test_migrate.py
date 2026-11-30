"""PHASE C: versioned, additive-only migrations with automatic backup."""

import re
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, text

from app.db import migrate

FORBIDDEN = re.compile(r"\b(DROP|DELETE|TRUNCATE|ALTER\s+TABLE\s+\w+\s+(?:DROP|RENAME))\b|\bUPDATE\s+\w+\s+SET\b", re.I)
# The one UPDATE form allowed: filling a column only where it is still empty (never overwrites a value),
# e.g. SI-C 0004 `UPDATE users SET role = 'ADMIN' WHERE role IS NULL` for a column added by the same release.
FILL_NULL = re.compile(r"\bUPDATE\s+\w+\s+SET\s+(\w+)\s*=\s*'[A-Z_]+'\s+WHERE\s+\1\s+IS\s+NULL\s*\"", re.I)


def test_migration_files_are_additive_only():
    files = sorted(migrate.MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.py"))
    assert [f.name[:4] for f in files] == [f"{i:04d}" for i in range(1, len(files) + 1)]  # no gaps
    for f in files:
        code = "\n".join(line for line in f.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("#"))
        assert not FORBIDDEN.search(FILL_NULL.sub("", code)), f"{f.name} must not drop/delete/update existing data"


def test_fill_null_exception_is_narrow():
    ok = "conn.exec_driver_sql(\"UPDATE users SET role = 'ADMIN' WHERE role IS NULL\")"
    assert not FORBIDDEN.search(FILL_NULL.sub("", ok))
    for bad in ("conn.exec_driver_sql(\"UPDATE users SET role = 'ADMIN'\")",  # every row
                "conn.exec_driver_sql(\"UPDATE users SET role = 'ADMIN' WHERE name IS NULL\")",  # another column's NULL
                "conn.exec_driver_sql(\"UPDATE users SET role = 'ADMIN' WHERE role IS NULL OR 1=1\")",  # widened condition
                "conn.exec_driver_sql(\"UPDATE users SET role = 'ADMIN' WHERE role IS NULL; DELETE FROM users\")"):
        assert FORBIDDEN.search(FILL_NULL.sub("", bad)), bad


def test_current_database_is_at_the_latest_version():
    from app.db.session import engine

    with engine.connect() as conn:
        versions = [v for (v,) in conn.execute(text("SELECT version FROM schema_version ORDER BY version"))]
        assert versions == [m.version for m in migrate.discover()]
        conn.execute(text("SELECT terms FROM chunks_fts LIMIT 1")).all()  # the word index exists (FTS5 on SQLite, a table on PostgreSQL)


def _old_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE meetings (id TEXT PRIMARY KEY, title TEXT)")
    con.execute("INSERT INTO meetings VALUES ('m1', '기존 회의')")
    con.commit()
    con.close()


def test_backup_before_first_versioning_then_idempotent(tmp_path):
    db = tmp_path / "meeting.db"
    _old_db(db)
    eng = create_engine(f"sqlite:///{db}")
    assert migrate.run(eng, db) == [m.version for m in migrate.discover()]
    backups = list((tmp_path / "backups").glob("meeting-before-versioning-*.db"))
    assert len(backups) == 1
    assert sqlite3.connect(backups[0]).execute("SELECT title FROM meetings").fetchone() == ("기존 회의",)  # the copy is complete
    assert migrate.run(eng, db) == []  # nothing pending → no second backup, no change
    assert len(list((tmp_path / "backups").iterdir())) == 1
    with eng.connect() as c:
        assert c.execute(text("SELECT title FROM meetings")).scalar() == "기존 회의"


def test_new_migration_is_applied_once_with_backup(tmp_path):
    db = tmp_path / "meeting.db"
    _old_db(db)
    mig = tmp_path / "migs"
    mig.mkdir()
    (mig / "0001_a.py").write_text('VERSION = 1\nNAME = "a"\n\ndef upgrade(conn):\n    conn.exec_driver_sql("CREATE TABLE a (x)")\n')
    eng = create_engine(f"sqlite:///{db}")
    assert migrate.run(eng, db, mig) == [1]
    (mig / "0002_b.py").write_text('VERSION = 2\nNAME = "b"\n\ndef upgrade(conn):\n    conn.exec_driver_sql("CREATE TABLE b (x)")\n')
    assert migrate.run(eng, db, mig) == [2]
    assert list((tmp_path / "backups").glob("meeting-before-v0002-*.db"))
    with eng.connect() as c:
        assert [r for (r,) in c.execute(text("SELECT version FROM schema_version ORDER BY version"))] == [1, 2]


def test_failed_migration_is_rolled_back_and_not_recorded(tmp_path):
    db = tmp_path / "meeting.db"
    _old_db(db)
    mig = tmp_path / "migs"
    mig.mkdir()
    (mig / "0001_bad.py").write_text('VERSION = 1\nNAME = "bad"\n\ndef upgrade(conn):\n    conn.exec_driver_sql("CREATE TABLE half (x)")\n    raise RuntimeError("boom")\n')
    eng = create_engine(f"sqlite:///{db}")
    try:
        migrate.run(eng, db, mig)
    except RuntimeError:
        pass
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM schema_version")).scalar() == 0
        assert c.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='half'").first() is None



class _Capture:
    def __init__(self):
        import logging

        self.records: list[str] = []
        self.handler = logging.Handler(level=logging.WARNING)
        self.handler.emit = lambda r: self.records.append(r.getMessage())
        self.logger = logging.getLogger("app.db.migrate")

    def __enter__(self):
        self.logger.addHandler(self.handler)
        return self

    def __exit__(self, *exc):
        self.logger.removeHandler(self.handler)

    @property
    def text(self) -> str:
        return "\n".join(self.records)


def test_changed_applied_migration_is_reported_unless_declared_equivalent(tmp_path):
    import hashlib

    mdir = tmp_path / "migs"
    mdir.mkdir()
    f = mdir / "0001_one.py"
    original = 'VERSION = 1\nNAME = "one"\n\n\ndef upgrade(conn):\n    return None\n'
    f.write_text(original, encoding="utf-8")
    db = tmp_path / "x.db"
    eng = create_engine(f"sqlite:///{db}")
    assert migrate.run(eng, db, directory=mdir) == [1]
    f.write_text(original + "# edited after it was applied\n", encoding="utf-8")
    with _Capture() as log1:
        assert migrate.run(eng, db, directory=mdir) == []
    assert "changed after it was applied" in log1.text
    old = hashlib.sha256(original.encode()).hexdigest()
    f.write_text(original + f'PREVIOUS_CHECKSUMS = ("{old}",)\n', encoding="utf-8")
    with _Capture() as log2:
        assert migrate.run(eng, db, directory=mdir) == []  # still not re-run
    assert "changed after it was applied" not in log2.text
