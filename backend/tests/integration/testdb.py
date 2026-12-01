"""SI-M: read-only look at the isolated database of an integration run — the SQLite file in OFFLINE_DATA_DIR or the
throw-away PostgreSQL database scripts/offline/run-offline-test.sh created (DATABASE_URL). Never the real database."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

ROOT = Path(__file__).resolve().parents[3]
_engine: Engine | None = None


def url() -> str:
    return os.environ.get("DATABASE_URL") or f"sqlite:///{Path(os.environ['OFFLINE_DATA_DIR']) / 'meeting.db'}"


def engine() -> Engine:
    global _engine  # noqa: PLW0603
    if _engine is None:
        u = make_url(url())
        if u.get_backend_name() == "sqlite":
            path = Path(u.database or "").resolve()
            if path == (ROOT / "database" / "meeting.db").resolve():
                raise SystemExit("통합 테스트가 실제 DB(database/meeting.db)를 읽으려 했습니다.")
            _engine = create_engine(f"sqlite:///file:{path}?mode=ro&uri=true")
        else:
            if u.database == "lawa" or not (u.database or "").startswith("lawa_e2e_"):
                raise SystemExit(f"통합 테스트는 lawa_e2e_* 임시 DB만 읽습니다 (지금: {u.database}).")
            _engine = create_engine(u, pool_size=1, connect_args={"options": "-c default_transaction_read_only=on"})
    return _engine


def dialect() -> str:
    return engine().dialect.name


def rows(sql: str, **params) -> list[tuple]:
    with engine().connect() as c:
        return [tuple(r) for r in c.execute(text(sql), params)]


def seconds(start: str, end: str) -> str:
    """SQL for end − start in seconds."""
    return f"extract(epoch from ({end} - {start}))" if dialect() == "postgresql" else f"(julianday({end}) - julianday({start})) * 86400"
