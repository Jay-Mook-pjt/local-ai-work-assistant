"""SI-L: the daily backup (launchd runs it at 03:00; it can also be run by hand).

    cd backend && .venv/bin/python -m app.ops.backup [--keep 30] [--label daily]

* Makes a backup the same way as the admin screen's ‘지금 백업’ (SQLite: .db copy; PostgreSQL: pg_dump .dump),
  checked after writing.
* Keeps the newest `--keep` backups OF THIS LABEL ONLY (user decision 2026-11-30: 30 daily backups). Manual backups,
  backups taken before an update, and any other file in the folder are never deleted. Nothing is deleted when the
  new backup failed. `--keep 0` keeps everything.
* Also archives big app logs (app.ops.logs). Prints and returns a short result; exit code 1 on failure.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys

log = logging.getLogger("app.ops.backup")


def prune(label: str, keep: int) -> list[str]:
    """Deletes the oldest backups whose name has -<label>- beyond the newest `keep`; returns the deleted names."""
    from app.services import admin  # noqa: PLC0415

    if keep <= 0:
        return []
    mine = [b for b in admin.list_backups() if re.search(rf"-{re.escape(label)}-\d{{8}}-\d{{6}}\.(db|dump)$", b["name"])]
    mine.sort(key=lambda b: re.search(r"(\d{8}-\d{6})\.(db|dump)$", b["name"]).group(1), reverse=True)  # the timestamp in the name: newest first
    gone = []
    d = admin.backup_dir()
    for b in mine[keep:]:
        p = d / b["name"]
        if p.is_file() and not p.is_symlink() and p.parent == d:
            p.unlink()
            gone.append(b["name"])
    return gone


def run(label: str = "daily", keep: int = 30) -> dict:
    from app.services import admin  # noqa: PLC0415

    if not re.fullmatch(r"[a-z]{2,20}", label) or label == "manual":
        raise ValueError("label must be 2–20 lower-case letters and not 'manual'")
    b = admin.create_backup(label)  # raises on failure → nothing is pruned
    gone = prune(label, keep)
    from app.ops import logs  # noqa: PLC0415

    archived = logs.archive()
    from app.core import audit  # noqa: PLC0415
    from app.db.session import SessionLocal  # noqa: PLC0415

    with SessionLocal() as db:
        audit.record(db, "BACKUP_CREATE", actor="system", target_type="backup", target_id=b["name"],
                     detail={"size": b["size"], "label": label, "pruned": gone, "logs_archived": archived})
    return {"backup": b["name"], "size": b["size"], "pruned": gone, "logs_archived": archived}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="정기 백업 (같은 종류의 오래된 백업만 정리)")
    p.add_argument("--label", default="daily")
    p.add_argument("--keep", type=int, default=30)
    a = p.parse_args(argv)
    try:
        r = run(a.label, a.keep)
    except Exception as exc:  # noqa: BLE001 - reported for launchd's log, exit code 1
        print(f"백업 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"백업: {r['backup']} ({r['size']} bytes) · 정리한 {a.label} 백업 {len(r['pruned'])}개 · 보관 처리한 로그 {len(r['logs_archived'])}개")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
