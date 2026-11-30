"""SI-L: copy the app's SQLite database into an EMPTY PostgreSQL database, then prove the copy is complete.

    cd backend
    .venv/bin/python -m app.db.transfer --source sqlite:///../database/meeting.db \\
        --target postgresql+psycopg://lawa@127.0.0.1:5432/lawa            # a dry run: checks only
    … --execute                                                            # copies, then verifies

The password of the target is read from the PGPASSWORD environment variable (never typed on the command line).

* The source is opened read-only and is never changed. Stop the app (backend + worker) first, so nothing is
  written while copying; the tool refuses a source that is not at the latest migration version.
* The target must have no app data (it refuses otherwise — it never overwrites or deletes anything).
* Every table of the app (61), the migration record (schema_version, same checksums) and the word index
  (chunks_fts: the pre-processed words, not FTS5's internal tables) are copied in foreign-key order; rows of
  tables that point to themselves (e.g. a WBS item's parent) are inserted parents first.
* Verification: for every table the row count and a digest of every row's values (read back through the same
  column types on both sides) must be equal. Any difference → exit code 1 and the table is named.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime
from typing import Any

from sqlalchemy import Engine, MetaData, Table, create_engine, func, inspect, select, text

BATCH = 500


class TransferError(Exception):
    pass


def _models():
    import app.models  # noqa: F401, PLC0415 - registers every table
    from app.db.session import Base  # noqa: PLC0415

    return Base.metadata


def _source(url: str) -> Engine:
    if not url.startswith("sqlite:///"):
        raise TransferError("원본은 SQLite 주소(sqlite:///…)여야 합니다.")
    path = url[len("sqlite:///"):]
    if not os.path.isfile(path):
        raise TransferError(f"원본 파일이 없습니다: {path}")
    import sqlite3  # noqa: PLC0415

    return create_engine("sqlite://", creator=lambda: sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False))


def _target(url: str) -> Engine:
    if not url.startswith("postgresql"):
        raise TransferError("대상은 PostgreSQL 주소(postgresql+psycopg://…)여야 합니다.")
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    u = make_url(url)
    if u.password is None and os.environ.get("PGPASSWORD"):
        u = u.set(password=os.environ["PGPASSWORD"])
    return create_engine(u, json_serializer=lambda o: json.dumps(o, ensure_ascii=False))


def _plain_tables(eng: Engine) -> set[str]:
    return set(inspect(eng).get_table_names())


def check(src: Engine, dst: Engine) -> dict:
    """What would be copied; raises TransferError when it must not run."""
    from app.db import migrate  # noqa: PLC0415

    md = _models()
    have = _plain_tables(src)
    missing = [t.name for t in md.sorted_tables if t.name not in have]
    if missing:
        raise TransferError(f"원본에 앱 테이블이 없습니다: {', '.join(missing)} — 원본을 최신 버전 앱으로 한 번 실행한 뒤 다시 하세요.")
    with src.connect() as c:
        versions = [v for (v,) in c.execute(text("SELECT version FROM schema_version ORDER BY version"))]
        counts = {t.name: c.execute(select(func.count()).select_from(t)).scalar() for t in md.sorted_tables}
        counts["chunks_fts"] = c.execute(text("SELECT count(*) FROM chunks_fts")).scalar()
    latest = [m.version for m in migrate.discover()]
    if versions != latest:
        raise TransferError(f"원본의 마이그레이션 버전 {versions}이(가) 앱의 {latest}와 다릅니다. 원본을 최신 버전 앱으로 실행한 뒤 다시 하세요.")
    existing = _plain_tables(dst)
    with dst.connect() as c:
        filled = [t for t in sorted(existing) if c.execute(text(f'SELECT 1 FROM "{t}" LIMIT 1')).first() is not None]  # names from the catalogue
    if filled:
        raise TransferError(f"대상 데이터베이스에 이미 데이터가 있습니다({', '.join(filled[:5])}…). 빈 데이터베이스에만 옮깁니다.")
    return {"tables": len(md.sorted_tables), "rows": counts, "schema_versions": versions}


def _parents_first(rows: list[dict], table: Table) -> list[dict]:
    """Rows of a table that references itself, ordered so every parent comes before its children."""
    selfs = [fk.parent.name for fk in table.foreign_keys if fk.column.table is table]
    if not selfs:
        return rows
    pk = next(iter(table.primary_key.columns)).name
    ids = {r[pk] for r in rows}
    done: set = set()
    out: list[dict] = []
    pending = rows
    while pending:
        nxt = [r for r in pending if all(r[c] is None or r[c] in done or r[c] not in ids for c in selfs)]
        if not nxt:  # a loop of references: cannot happen with the app's data; refuse rather than guess
            raise TransferError(f"{table.name}: 서로를 가리키는 행이 있어 순서를 정할 수 없습니다.")
        out += nxt
        done |= {r[pk] for r in nxt}
        keep = {id(r) for r in nxt}
        pending = [r for r in pending if id(r) not in keep]
    return out


def copy(src: Engine, dst: Engine) -> None:
    from app.db.session import Base  # noqa: PLC0415

    md = _models()
    Base.metadata.create_all(dst)
    from app.db import migrate  # noqa: PLC0415

    fts_twin = next(m for m in migrate.discover() if m.version == 2).load("postgresql")
    with dst.begin() as d:
        fts_twin.upgrade(d)  # the word-index table
        d.exec_driver_sql("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)")
    with src.connect() as s, dst.begin() as d:  # one transaction: all or nothing
        for t in md.sorted_tables:
            rows = [dict(r._mapping) for r in s.execute(select(t))]
            ordered = _parents_first(rows, t)
            for i in range(0, len(ordered), BATCH):
                d.execute(t.insert(), ordered[i:i + BATCH])
        sv = MetaData()
        schema_version = Table("schema_version", sv, autoload_with=d)
        d.execute(schema_version.insert(), [dict(r._mapping) for r in s.execute(text("SELECT version, name, applied_at, checksum FROM schema_version"))])
        fts = [dict(r._mapping) for r in s.execute(text("SELECT terms, chunk_id, project_id, source_kind FROM chunks_fts"))]
        for i in range(0, len(fts), BATCH):
            d.execute(text("INSERT INTO chunks_fts (terms, chunk_id, project_id, source_kind) VALUES (:terms, :chunk_id, :project_id, :source_kind)"),
                      fts[i:i + BATCH])


def _norm(v: Any) -> Any:
    if isinstance(v, datetime):
        return ("dt", v.isoformat())
    if isinstance(v, date):
        return ("d", v.isoformat())
    if isinstance(v, (bytes, bytearray, memoryview)):
        return ("b", hashlib.sha256(bytes(v)).hexdigest())
    if isinstance(v, float):
        return ("f", repr(v))
    if isinstance(v, (dict, list)):
        return ("j", json.dumps(v, ensure_ascii=False, sort_keys=True))
    return v


def _digest(conn, stmt) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    for r in conn.execute(stmt):
        h.update(repr(tuple(_norm(v) for v in r)).encode())
        n += 1
    return n, h.hexdigest()


def verify(src: Engine, dst: Engine) -> list[dict]:
    md = _models()
    out = []
    with src.connect() as s, dst.connect() as d:
        for t in md.sorted_tables:
            order = list(t.primary_key.columns)
            (ns, hs_), (nd, hd) = _digest(s, select(t).order_by(*order)), _digest(d, select(t).order_by(*order))
            out.append({"table": t.name, "source": ns, "target": nd, "same": ns == nd and hs_ == hd})
        for name, sql in (("schema_version", "SELECT version, name, applied_at, checksum FROM schema_version ORDER BY version"),
                          ("chunks_fts", "SELECT chunk_id, source_kind, project_id, terms FROM chunks_fts ORDER BY chunk_id, source_kind")):
            (ns, hs_), (nd, hd) = _digest(s, text(sql)), _digest(d, text(sql))
            out.append({"table": name, "source": ns, "target": nd, "same": ns == nd and hs_ == hd})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SQLite → PostgreSQL (빈 대상에만, 원본은 읽기 전용)")
    p.add_argument("--source", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--execute", action="store_true", help="실제로 옮깁니다(없으면 검사만)")
    a = p.parse_args(argv)
    try:
        src, dst = _source(a.source), _target(a.target)
        plan = check(src, dst)
        total = sum(plan["rows"].values())
        print(f"원본: 테이블 {plan['tables']}개 + 단어 색인, 행 {total}개, 마이그레이션 {plan['schema_versions']}")
        if not a.execute:
            print("검사만 했습니다. 옮기려면 --execute를 붙이세요.")
            return 0
        copy(src, dst)
        result = verify(src, dst)
    except TransferError as exc:
        print(f"중단: {exc}", file=sys.stderr)
        return 2
    bad = [r for r in result if not r["same"]]
    for r in bad:
        print(f"불일치: {r['table']} 원본 {r['source']}행 / 대상 {r['target']}행", file=sys.stderr)
    print(f"검증: {len(result) - len(bad)}/{len(result)}개 테이블 일치 (행 수와 모든 값)")
    return 1 if bad else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
