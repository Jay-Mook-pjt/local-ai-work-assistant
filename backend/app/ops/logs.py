"""SI-L: keeps the app's log files from growing without limit — without deleting anything.

A *.log / *.out.log file in the log folder bigger than LIMIT is copied (gzip) to logs/archive/<name>-<timestamp>.gz
and then emptied in place (the running process keeps writing to the same file). Archives are never deleted
by the app."""

from __future__ import annotations

import gzip
import shutil
from datetime import datetime
from pathlib import Path

LIMIT = 50 * 1024 * 1024


def archive(log_dir: Path | None = None, limit: int = LIMIT) -> list[str]:
    from app.config import get_settings  # noqa: PLC0415

    d = log_dir or get_settings().log_dir
    out = []
    if not d.is_dir():
        return out
    dest = d / "archive"
    for p in sorted(d.glob("*.log")):
        if not p.is_file() or p.is_symlink() or p.stat().st_size <= limit:
            continue
        dest.mkdir(exist_ok=True)
        target = dest / f"{p.stem}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log.gz"
        with p.open("rb") as src, gzip.open(target, "wb") as gz:
            shutil.copyfileobj(src, gz)
        with gzip.open(target, "rb") as gz:  # the archive is readable before the log is emptied
            gz.read(1)
        with p.open("r+b") as f:
            f.truncate(0)
        out.append(target.name)
    return out
