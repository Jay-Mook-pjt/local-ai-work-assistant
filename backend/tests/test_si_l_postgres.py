"""SI-L: running on PostgreSQL — migration twins, the migration runner, the word index, and the SQLite → PostgreSQL
transfer with its verification. Run with TEST_DATABASE_URL=postgresql+psycopg://… (skipped on SQLite, except the
engine-independent parts)."""

from __future__ import annotations

import secrets
import sqlite3
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, inspect, select, text

from app.db import migrate, transfer
from app.db.session import Base, engine
from app.models import ActionItem, DeliverableType, EmbeddingCache, Meeting, Organization, Project
from tests.conftest import postgres_only


# ---- engine-independent ---------------------------------------------------------------------------------


def test_parents_come_first_for_self_references():
    t = Organization.__table__
    rows = [{"id": "c", "parent_id": "b"}, {"id": "b", "parent_id": "a"}, {"id": "a", "parent_id": None}, {"id": "x", "parent_id": "gone"}]
    assert [r["id"] for r in transfer._parents_first(rows, t)] == ["a", "x", "b", "c"]
    with pytest.raises(transfer.TransferError):
        transfer._parents_first([{"id": "p", "parent_id": "q"}, {"id": "q", "parent_id": "p"}], t)


def test_every_sqlite_migration_has_a_postgresql_twin():
    for m in migrate.discover():
        twin = m.load("postgresql")
        assert twin.VERSION == m.version and callable(twin.upgrade)


def test_a_migration_without_a_twin_is_refused_on_postgresql(tmp_path):
    (tmp_path / "0001_x.py").write_text('VERSION = 1\nNAME = "x"\n\ndef upgrade(conn):\n    conn.exec_driver_sql("PRAGMA x")\n')
    (tmp_path / "0002_y.py").write_text('VERSION = 2\nNAME = "y"\nPORTABLE = True\n\ndef upgrade(conn):\n    pass\n')
    one, two = migrate.discover(tmp_path)
    with pytest.raises(RuntimeError, match="no postgresql version"):
        one.load("postgresql")
    assert two.load("postgresql").PORTABLE is True
    assert one.load("sqlite").VERSION == 1


# ---- on PostgreSQL ---------------------------------------------------------------------------------------


@postgres_only
def test_fresh_postgresql_database_gets_every_migration(db):
    with engine.connect() as c:
        assert [v for (v,) in c.execute(text("SELECT version FROM schema_version ORDER BY version"))] == [m.version for m in migrate.discover()]
        idx = {r[0] for r in c.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'chunks_fts'"))}
    assert "ix_chunks_fts_terms" in idx
    twin = next(m for m in migrate.discover() if m.version == 5).load("postgresql")
    for _ in range(2):  # idempotent (the test tables are emptied before each test, so the rows are added here)
        with engine.begin() as c:
            twin.upgrade(c)
    assert db.scalar(select(func.count()).select_from(DeliverableType).where(DeliverableType.project_id.is_(None))) == 13


@postgres_only
def test_runner_applies_portable_migrations_once_with_a_pg_dump_first(tmp_path, db):
    from app.config import get_settings

    db.add(Project(project_code="BK", name="백업 확인"))
    db.commit()
    d = tmp_path / "m"
    d.mkdir()
    for m in migrate.discover():
        (d / m.path.name).write_bytes(m.path.read_bytes())  # the applied ones, unchanged
    (d / "0099_t.py").write_text('VERSION = 99\nNAME = "t"\nPORTABLE = True\n\ndef upgrade(conn):\n'
                                 '    conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS si_l_probe (id INTEGER)")\n')
    before = set(get_settings().resolved_backup_dir.glob("*.dump")) if get_settings().resolved_backup_dir.is_dir() else set()
    try:
        assert migrate.run(engine, None, d) == [99]
        assert migrate.run(engine, None, d) == []  # once
        dumps = set(get_settings().resolved_backup_dir.glob("*.dump")) - before
        assert len(dumps) == 1 and "-before-v0099-" in next(iter(dumps)).name
    finally:
        with engine.begin() as c:
            c.exec_driver_sql("DROP TABLE IF EXISTS si_l_probe")
            c.exec_driver_sql("DELETE FROM schema_version WHERE version = 99")


@postgres_only
def test_failed_migration_leaves_nothing_on_postgresql(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    for m in migrate.discover():
        (d / m.path.name).write_bytes(m.path.read_bytes())
    with engine.begin() as c:  # a leftover of an earlier interrupted run would hide the result
        c.exec_driver_sql("DROP TABLE IF EXISTS si_l_half")
    (d / "0098_bad.py").write_text('VERSION = 98\nNAME = "bad"\nPORTABLE = True\n\ndef upgrade(conn):\n'
                                   '    conn.exec_driver_sql("CREATE TABLE si_l_half (id INTEGER)")\n    raise RuntimeError("boom")\n')
    with pytest.raises(RuntimeError, match="boom"):
        migrate.run(engine, None, d)
    with engine.connect() as c:
        assert not inspect(c).has_table("si_l_half")
        assert c.execute(text("SELECT count(*) FROM schema_version WHERE version = 98")).scalar() == 0


@postgres_only
def test_word_index_finds_korean_bigrams_on_postgresql(client):
    from tests.test_knowledge import add

    pid = client.post("/api/projects", json={"name": "검색 확인", "project_code": "SRC"}).json()["id"]
    body = "청약 철회 기간은 계약일로부터 15일입니다. 해지 환급금은 별도로 안내합니다.".encode()
    assert add(client, pid, "안내.txt", body, "text/plain")["text_status"] == "EXTRACTED"
    r = client.post("/api/search", json={"project_id": pid, "query": "청약 철회", "kinds": ["DOCUMENT"]}).json()
    assert r["documents"] and "청약" in r["documents"][0]["snippet"]
    assert client.post("/api/search", json={"project_id": pid, "query": "보험금 지급", "kinds": ["DOCUMENT"]}).json()["documents"] == []


# ---- transfer ------------------------------------------------------------------------------------------------


@pytest.fixture
def pg_target():
    """A throw-away, empty PostgreSQL database next to the test database (dropped afterwards)."""
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL로 실행할 때만 (TEST_DATABASE_URL)")
    name = f"lawa_xfer_{secrets.token_hex(4)}"
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = engine.url.set(database=name)
    yield url
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


def _sqlite_source(path: Path) -> str:
    """An up-to-date SQLite app database with tricky values: a child stored before its parent, JSON, bytes, dates."""
    import app.models  # noqa: F401

    url = f"sqlite:///{path}"
    eng = create_engine(url)
    Base.metadata.create_all(eng)
    migrate.run(eng, None)
    now = datetime(2026, 11, 30, 1, 2, 3, tzinfo=UTC)
    with eng.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys=OFF")
        c.execute(Organization.__table__.insert(), [{"id": "c" * 32, "name": "팀", "parent_id": "p" * 32, "created_at": now},
                                                    {"id": "p" * 32, "name": "본부", "parent_id": None, "created_at": now}])
        c.execute(Project.__table__.insert(), [{"id": "1" * 32, "project_code": "TR", "name": "이전 확인", "keywords": ["청약", "해지"],
                                                "created_at": now, "updated_at": now}])
        c.execute(Meeting.__table__.insert(), [{"id": "2" * 32, "title": "회의 ‘따옴표’", "meeting_date": date(2026, 11, 20), "attendees": ["김", "이"],
                                                "purpose": "", "agenda": [], "instructions": "", "status": "COMPLETED", "project_id": "1" * 32,
                                                "created_at": now, "updated_at": now, "created_by": "tester"}])
        c.execute(ActionItem.__table__.insert(), [{"id": "4" * 32, "meeting_id": "2" * 32, "task": "후속", "related_action_item_id": "3" * 32},
                                                  {"id": "3" * 32, "meeting_id": "2" * 32, "task": "먼저", "related_action_item_id": None}])
        c.execute(EmbeddingCache.__table__.insert(), [{"id": uuid.uuid4().hex, "model": "m", "text_hash": "a" * 64, "dim": 2,
                                                      "vector": b"\x00\x01\xff", "created_at": now}])
        c.exec_driver_sql("INSERT INTO chunks_fts (terms, chunk_id, project_id, source_kind) VALUES ('청약 약철 철회', 'k1', '%s', 'KNOWLEDGE')" % ("1" * 32))
    eng.dispose()
    return url


@postgres_only
def test_transfer_copies_everything_and_verifies(tmp_path, pg_target, capsys):
    src = _sqlite_source(tmp_path / "src.db")
    before = sqlite3.connect(tmp_path / "src.db").execute("SELECT count(*) FROM organizations").fetchone()
    target = pg_target.render_as_string(hide_password=False)
    assert transfer.main(["--source", src, "--target", target]) == 0  # dry run
    assert "검사만" in capsys.readouterr().out
    assert not inspect(create_engine(pg_target)).get_table_names()  # nothing written by the dry run
    assert transfer.main(["--source", src, "--target", target, "--execute"]) == 0
    assert "일치" in capsys.readouterr().out
    t = create_engine(pg_target)
    with t.connect() as c:
        assert c.execute(text("SELECT parent_id FROM organizations WHERE name = '팀'")).scalar() == "p" * 32
        assert c.execute(text("SELECT keywords FROM projects")).scalar() == ["청약", "해지"]
        assert bytes(c.execute(text("SELECT vector FROM embedding_cache")).scalar()) == b"\x00\x01\xff"
        assert c.execute(text("SELECT count(*) FROM chunks_fts WHERE to_tsvector('simple', terms) @@ phraseto_tsquery('simple', '철회')")).scalar() == 1
        assert [v for (v,) in c.execute(text("SELECT version FROM schema_version ORDER BY 1"))] == [m.version for m in migrate.discover()]
    # the source was opened read-only and is unchanged
    assert sqlite3.connect(tmp_path / "src.db").execute("SELECT count(*) FROM organizations").fetchone() == before
    # never into a database that already has data
    assert transfer.main(["--source", src, "--target", target, "--execute"]) == 2
    assert "이미 데이터가 있습니다" in capsys.readouterr().err
    # the verification notices a changed value
    with t.begin() as c:
        c.execute(text("UPDATE meetings SET title = '바뀜'"))
    bad = [r for r in transfer.verify(transfer._source(src), t) if not r["same"]]
    assert [r["table"] for r in bad] == ["meetings"]
    t.dispose()


@postgres_only
def test_transfer_refuses_an_outdated_source(tmp_path, pg_target, capsys):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE meetings (id TEXT)")
    con.close()
    assert transfer.main(["--source", f"sqlite:///{p}", "--target", pg_target.render_as_string(hide_password=False), "--execute"]) == 2
    assert "앱 테이블이 없습니다" in capsys.readouterr().err
