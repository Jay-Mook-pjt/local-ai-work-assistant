"""Ops/dev separation PHASE 1: which version is running — shown by /api/health and the development banner.

* version: the VERSION file at the project root (a release sets it; PHASE 2)
* commit: the RELEASE_COMMIT file an installed release package carries (PHASE 2; it wins, so an install that sits
  inside some other git folder, or a git checkout upgraded from a package, still reports the release), otherwise
  `git rev-parse` of this checkout; `dirty` = tracked files changed since that commit (only known from git)
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass

from app.config import PROJECT_ROOT

_CACHE: tuple[float, AppVersion] | None = None
CACHE_SECONDS = 30.0


@dataclass(frozen=True)
class AppVersion:
    version: str
    commit: str | None
    dirty: bool | None


def _read(name: str) -> str | None:
    p = PROJECT_ROOT / name
    try:
        v = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return v[:64] or None


def _git(*args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(PROJECT_ROOT), *args], capture_output=True, text=True, timeout=3, check=False)  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def current() -> AppVersion:
    global _CACHE  # noqa: PLW0603
    now = time.monotonic()
    if _CACHE is not None and now - _CACHE[0] < CACHE_SECONDS:
        return _CACHE[1]
    dirty: bool | None = None
    commit = _read("RELEASE_COMMIT")
    if commit is None:
        commit = _git("rev-parse", "--short=7", "HEAD")
        if commit is not None:
            status = _git("status", "--porcelain", "--untracked-files=no")
            dirty = None if status is None else bool(status)
    v = AppVersion(version=_read("VERSION") or "0.0.0", commit=commit, dirty=dirty)
    _CACHE = (now, v)
    return v
