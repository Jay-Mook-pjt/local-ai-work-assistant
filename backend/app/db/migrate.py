"""Versioned migrations on top of create_all + _add_missing_columns (PHASE C).

init_db(): create_all → _add_missing_columns → apply pending backend/migrations/NNNN_*.py,
each in its own transaction, recorded in schema_version. Before applying anything to an
existing database file, a consistent copy is written to <database dir>/backups/.

SI-L (PostgreSQL): a migration written for SQLite (0001–0005, which are never edited once applied) runs on
PostgreSQL through its twin in migrations/postgresql/ with the same number; new migrations that use only
portable SQL say PORTABLE = True and need no twin. A migration with neither is refused on PostgreSQL. Before
applying anything to an existing PostgreSQL database, a pg_dump copy is written to the backup folder (BACKUP_DIR, default database/backups/).
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
FILE_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.py$")


@dataclass
class Migration:
    version: int
    name: str
    path: Path
    checksum: str

    def load(self, dialect: str = "sqlite"):
        mod = _load_file(self.path, f"migration_{self.version:04d}")
        if mod.VERSION != self.version:
            raise RuntimeError(f"{self.path.name}: VERSION {mod.VERSION} does not match file name")
        if dialect == "sqlite" or getattr(mod, "PORTABLE", False):
            return mod
        twins = sorted((self.path.parent / dialect).glob(f"{self.version:04d}_*.py"))
        if not twins:
            raise RuntimeError(f"migration {self.version:04d} has no {dialect} version (add migrations/{dialect}/{self.path.name} or mark it PORTABLE)")
        twin = _load_file(twins[0], f"migration_{dialect}_{self.version:04d}")
        if twin.VERSION != self.version:
            raise RuntimeError(f"{twins[0].name}: VERSION {twin.VERSION} does not match")
        return twin


def _load_file(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    out = []
    for p in sorted(directory.glob("*.py")):
        m = FILE_RE.match(p.name)
        if not m:
            continue
        src = p.read_bytes()
        name = re.search(rb'^NAME\s*=\s*"([^"]*)"', src, re.M)
        out.append(Migration(int(m.group(1)), name.group(1).decode() if name else p.stem, p, hashlib.sha256(src).hexdigest()))
    versions = [m.version for m in out]
    if len(set(versions)) != len(versions):
        raise RuntimeError(f"duplicate migration versions: {versions}")
    return out


def applied_versions(engine: Engine) -> dict[int, str]:
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)"
        )
        return {v: c for v, c in conn.execute(text("SELECT version, checksum FROM schema_version"))}


def previous_checksums(m: Migration) -> tuple[str, ...]:
    """Checksums of earlier revisions of an already-applied migration that produced the same result
    (declared in the file as PREVIOUS_CHECKSUMS, with the reason). Those are not reported as changed."""
    src = m.path.read_text(encoding="utf-8")
    found = re.search(r"^PREVIOUS_CHECKSUMS\s*=\s*\(([^)]*)\)", src, re.M)
    return tuple(re.findall(r'"([0-9a-f]{64})"', found.group(1))) if found else ()


def backup(db_path: Path, label: str) -> Path | None:
    """Consistent copy via the SQLite backup API (safe while the app holds the DB open)."""
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    dest_dir = db_path.parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{db_path.stem}-before-{label}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(dest)
        with dst:
            src.backup(dst)
        dst.close()
    finally:
        src.close()
    log.info("Database backed up to %s", dest)
    return dest


def run(engine: Engine, db_path: Path | None, directory: Path = MIGRATIONS_DIR) -> list[int]:
    """Applies pending migrations. Returns the versions applied now."""
    migrations = discover(directory)
    done = applied_versions(engine)
    for m in migrations:
        if m.version in done and done[m.version] != m.checksum and done[m.version] not in previous_checksums(m):
            log.warning("Migration %04d was changed after it was applied (checksum differs) — not re-run", m.version)
    pending = [m for m in migrations if m.version not in done]
    if not pending:
        return []
    dialect = engine.dialect.name
    mods = [(m, m.load(dialect)) for m in pending]  # every pending one must exist for this database before anything runs
    if db_path is not None and done:  # an existing, already-versioned database: keep a copy first
        backup(db_path, f"v{pending[0].version:04d}")
    elif db_path is not None and _has_user_tables(engine):  # first run on a pre-versioning database
        backup(db_path, "versioning")
    elif dialect == "postgresql" and (done or _has_user_tables(engine)):
        backup_postgres(engine, f"v{pending[0].version:04d}")
    applied = []
    for m, mod in mods:
        record = {"v": m.version, "n": m.name, "t": datetime.now(UTC).isoformat(timespec="seconds"), "c": m.checksum}
        if dialect == "sqlite":
            # pysqlite does not put DDL inside its implicit transactions, so the transaction is
            # explicit: a migration that fails half-way leaves nothing behind.
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    mod.upgrade(conn)
                    conn.execute(text("INSERT INTO schema_version (version, name, applied_at, checksum) VALUES (:v, :n, :t, :c)"), record)
                    conn.exec_driver_sql("COMMIT")
                except BaseException:
                    conn.exec_driver_sql("ROLLBACK")
                    raise
        else:  # PostgreSQL DDL is transactional: one transaction per migration
            with engine.begin() as conn:
                mod.upgrade(conn)
                conn.execute(text("INSERT INTO schema_version (version, name, applied_at, checksum) VALUES (:v, :n, :t, :c)"), record)
        log.info("Applied migration %04d %s", m.version, m.name)
        applied.append(m.version)
    return applied


def _has_user_tables(engine: Engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.exec_driver_sql("SELECT 1 FROM meetings LIMIT 1").first()) if _table_exists(conn, "meetings") else False


def _table_exists(conn, name: str) -> bool:
    from sqlalchemy import inspect  # noqa: PLC0415

    return inspect(conn).has_table(name)


def pg_tool(name: str) -> str:
    """pg_dump / pg_restore / psql: PG_BIN_DIR, else the Homebrew postgresql@17 install, else PATH."""
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    for d in (os.environ.get("PG_BIN_DIR"), "/opt/homebrew/opt/postgresql@17/bin"):
        if d and (Path(d) / name).is_file():
            return str(Path(d) / name)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name}을(를) 찾을 수 없습니다. PostgreSQL 클라이언트를 설치하거나 PG_BIN_DIR을 지정하세요.")
    return found


def pg_env(url) -> tuple[list[str], dict[str, str]]:
    """Connection arguments for the PostgreSQL command-line tools; the password goes in the environment, never on the command line."""
    import os  # noqa: PLC0415

    args = ["-h", url.host or "127.0.0.1", "-p", str(url.port or 5432), "-U", url.username or "", "-d", url.database or ""]
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = str(url.password)
    return args, env


def backup_postgres(engine: Engine, label: str) -> Path:
    """pg_dump (custom format, a consistent snapshot while the app runs) into <project>/database/backups/."""
    import subprocess  # noqa: PLC0415

    from app.config import get_settings  # noqa: PLC0415

    dest_dir = get_settings().resolved_backup_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{engine.url.database}-before-{label}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.dump"
    args, env = pg_env(engine.url)
    subprocess.run([pg_tool("pg_dump"), *args, "-Fc", "-f", str(dest)], env=env, check=True, capture_output=True, timeout=600)
    log.info("Database backed up to %s", dest)
    return dest
