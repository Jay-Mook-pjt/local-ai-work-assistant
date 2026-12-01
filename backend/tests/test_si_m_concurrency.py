"""SI-M: rebuilding one project's derived data from several requests at once (found by the load test and in the
2026-11-26 log: UNIQUE intel_cache → HTTP 500). Runs on SQLite and, with TEST_DATABASE_URL, on PostgreSQL."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.intelligence import decisions, engine
from app.models import DecisionThread, DecisionThreadItem, IntelCache, Project
from tests.test_decision_threads import data  # noqa: F401 — fixture


def _together(n: int, fn):
    bar = threading.Barrier(n)

    def run(i):
        bar.wait()
        with SessionLocal() as s:
            return fn(s, i)

    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(run, range(n)))


def test_one_build_and_one_row_when_many_ask_at_once(db):
    p = Project(project_code="CON", name="동시성")
    db.add(p)
    db.commit()
    builds = []

    def build():
        builds.append(1)
        time.sleep(0.2)  # slow enough for the others to arrive while it builds
        return {"n": len(builds)}

    out = _together(8, lambda s, i: engine.cached(s, p.id, "snapshot", build))
    assert len(builds) == 1  # the others waited and took the fresh row
    assert sorted(hit for _, hit in out) == [False] + [True] * 7
    assert all(payload == {"n": 1} for payload, _ in out)
    db.expire_all()
    row = db.scalar(select(IntelCache).where(IntelCache.project_id == p.id))
    assert row.hits == 7  # counted in SQL, none lost


def test_store_replaces_a_row_another_process_inserted_first(db, monkeypatch):
    p = Project(project_code="CON2", name="동시성2")
    db.add(p)
    db.commit()
    with SessionLocal() as other:  # "the worker" stores first …
        engine.store(other, p.id, "risks", "fp-a", {"by": "worker"})
        other.commit()
    real = engine._current
    calls = []

    def stale(s, pid, kind):  # … while this request still saw no row
        calls.append(1)
        return None if len(calls) == 1 else real(s, pid, kind)

    monkeypatch.setattr(engine, "_current", stale)
    engine.store(db, p.id, "risks", "fp-b", {"by": "api"})
    db.commit()
    rows = list(db.scalars(select(IntelCache).where(IntelCache.project_id == p.id).execution_options(populate_existing=True)))
    assert [(r.fingerprint, r.payload) for r in rows] == [("fp-b", {"by": "api"})]


def test_concurrent_decision_rebuilds_do_not_duplicate_threads(db, data):  # noqa: F811
    pid = data["P"].id
    with SessionLocal() as s:
        decisions.rebuild(s, pid)
    expected = db.scalar(select(func.count()).select_from(DecisionThread).where(DecisionThread.project_id == pid))
    items = db.scalar(select(func.count()).select_from(DecisionThreadItem))
    # wipe and rebuild from 6 sessions at once (API requests + the worker after a meeting)
    db.query(DecisionThreadItem).delete()
    db.query(DecisionThread).delete()
    db.commit()
    _together(6, lambda s, i: decisions.rebuild(s, pid))
    assert db.scalar(select(func.count()).select_from(DecisionThread).where(DecisionThread.project_id == pid)) == expected
    assert db.scalar(select(func.count()).select_from(DecisionThreadItem)) == items


def test_intelligence_page_for_many_users_at_once(client, db, data):  # noqa: F811
    pid = data["P"].id
    with SessionLocal() as s:  # the API path end to end, but through the same function the route calls
        from app.intelligence import overview  # noqa: PLC0415

        first = overview.build(s, pid)
    out = _together(8, lambda s, i: overview.build(s, pid))
    assert all(o.keys() == first.keys() for o in out)
    assert db.scalar(select(func.count()).select_from(IntelCache).where(IntelCache.project_id == pid)) >= 1


def test_a_row_this_session_read_earlier_is_read_again_after_the_lock(db, monkeypatch):
    from app.intelligence import engine as eng  # noqa: PLC0415

    p = Project(project_code="CON3", name="동시성3")
    db.add(p)
    db.commit()
    monkeypatch.setattr(eng, "project_fingerprint", lambda s, pid, today=None: "same")
    eng.cached(db, p.id, "snapshot", lambda: {"v": "old"})
    held = db.scalar(select(IntelCache).where(IntelCache.project_id == p.id))  # this session now holds the row object
    with SessionLocal() as other:  # meanwhile another request rebuilt it
        row = other.scalar(select(IntelCache).where(IntelCache.project_id == p.id))
        row.fingerprint, row.payload = "v1:new", {"v": "new"}
        other.commit()
    monkeypatch.setattr(eng, "project_fingerprint", lambda s, pid, today=None: "new")
    payload, hit = eng.cached(db, p.id, "snapshot", lambda: {"v": "rebuilt"})
    assert (payload, hit) == ({"v": "new"}, True)  # not rebuilt again from a stale copy
    assert held.payload == {"v": "new"}
