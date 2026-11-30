"""SQLAlchemy engine/session. Tables are added in PHASE 3."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    if url.startswith("sqlite:///"):
        Path(url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)
    extra = {} if url.startswith("sqlite") else {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 10}  # SI-L: PostgreSQL
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False} if url.startswith("sqlite") else {},
        # Keep Korean readable in JSON columns so LIKE search on them works.
        json_serializer=lambda obj: json.dumps(obj, ensure_ascii=False),
        **extra,
    )

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")  # API + worker share the DB
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    return engine


engine = _make_engine(get_settings().resolved_database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    import app.models  # noqa: F401, PLC0415  (registers tables on Base.metadata)

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    from app.db import migrate  # noqa: PLC0415

    migrate.run(engine, _sqlite_path(get_settings().resolved_database_url))


def is_sqlite() -> bool:
    """SI-L: the app runs on SQLite (default) or PostgreSQL (DATABASE_URL=postgresql+psycopg://…)."""
    return engine.dialect.name == "sqlite"


def _sqlite_path(url: str) -> Path | None:
    return Path(url[len("sqlite:///"):]) if url.startswith("sqlite:///") else None


def _add_missing_columns() -> None:
    """Minimal forward migration: adds nullable columns introduced after a table was
    created (create_all never alters existing tables). Data is never dropped."""
    from sqlalchemy import inspect, text  # noqa: PLC0415

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing and col.nullable:
                    ddl = col.type.compile(dialect=engine.dialect)
                    # SQLite allows a REFERENCES clause on ADD COLUMN when the default is NULL.
                    for fk in col.foreign_keys:
                        ddl += f' REFERENCES "{fk.column.table.name}" ("{fk.column.name}")'
                        if fk.ondelete:
                            ddl += f" ON DELETE {fk.ondelete}"
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
                    logging.getLogger(__name__).info("Added column %s.%s", table.name, col.name)
        # Indexes on columns added above (create_all only indexes tables it creates).
        for table in Base.metadata.sorted_tables:
            for index in table.indexes:
                index.create(conn, checkfirst=True)
