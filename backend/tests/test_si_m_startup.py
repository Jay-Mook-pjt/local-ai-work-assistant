"""SI-M: the backend and the worker start at the same moment on a database that is empty or needs a migration.
Only one of them may create tables / apply migrations at a time (closed-network runs: the backend failed to start with
UNIQUE pg_type / schema_version when both did). Several real processes, a fresh database each."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.db import migrate
from app.db.session import engine
from tests.conftest import postgres_only

BACKEND = Path(__file__).resolve().parents[1]
START = "from app.db.session import init_db; init_db()"


def _start_together(url: str, n: int = 4) -> list[subprocess.CompletedProcess]:
    env = os.environ | {"DATABASE_URL": url}
    procs = [subprocess.Popen([sys.executable, "-c", START], cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(n)]
    return [subprocess.CompletedProcess(p.args, p.wait(timeout=120), *p.communicate()) for p in procs]


def _versions(url: str) -> list[int]:
    e = create_engine(url)
    try:
        with e.connect() as c:
            return [r[0] for r in c.execute(text("SELECT version FROM schema_version ORDER BY version"))]
    finally:
        e.dispose()


def test_sqlite_processes_starting_together(tmp_path):
    url = f"sqlite:///{tmp_path / 'fresh.db'}"
    out = _start_together(url)
    assert [p.returncode for p in out] == [0] * len(out), [p.stderr[-800:] for p in out if p.returncode]
    assert _versions(url) == [m.version for m in migrate.discover()]


@postgres_only
def test_postgres_processes_starting_together():
    base = make_url(str(engine.url.render_as_string(hide_password=False)))
    name = f"lawa_test_start_{secrets.token_hex(4)}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
    url = base.set(database=name).render_as_string(hide_password=False)
    try:
        out = _start_together(url)
        assert [p.returncode for p in out] == [0] * len(out), [p.stderr[-800:] for p in out if p.returncode]
        assert _versions(url) == [m.version for m in migrate.discover()]
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
