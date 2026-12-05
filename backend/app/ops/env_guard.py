"""Ops/dev separation PHASE 1: a development profile must never reach production data.

When APP_ENV=dev, the settings are checked as soon as they are read (config.get_settings), before any database
connection, schema change (init_db), storage folder or log file is touched. Any of these stops the process:

* PROD_ROOT is not set, or this checkout IS the production folder
* the database is the production one: PostgreSQL on port 5432 or a database named `lawa`, or a SQLite file outside
  this checkout / inside the production folder
* storage, log or backup folders outside this checkout (or inside the production folder)
* the production ports (backend 8000) or the production session cookie name
* an SMTP server or sender configured (development never sends real mail)

The production profile (APP_ENV=development/production) is not checked here and behaves as before.
This is a guard against mistakes (a stale DATABASE_URL in the shell, a copied .env), not a security boundary.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy.engine import make_url

if TYPE_CHECKING:
    from app.config import Settings

DEV_ENVS = {"dev"}
PROD_DB_PORTS = {5432}
PROD_DB_NAMES = {"lawa"}
PROD_BACKEND_PORTS = {8000}
PROD_COOKIE = "lawa_session"


class ProductionDataError(RuntimeError):
    """The development profile points at production data."""


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def problems(s: Settings, project_root: Path) -> list[str]:
    """What is wrong with a development profile (empty = safe). Messages never contain passwords."""
    if s.app_env not in DEV_ENVS:
        return []
    out: list[str] = []
    prod = Path(s.prod_root).expanduser() if s.prod_root else None
    if prod is None:
        out.append("PROD_ROOT(운영 폴더 경로)가 비어 있습니다")
    elif project_root.resolve() == prod.resolve():
        out.append(f"개발 프로필로 운영 폴더({prod})를 실행하려 합니다")

    url = make_url(s.resolved_database_url)
    if url.get_backend_name() == "sqlite":
        db_file = Path(url.database or "")
        if not _inside(db_file, project_root) or (prod is not None and _inside(db_file, prod)):
            out.append(f"SQLite DB가 개발 폴더 밖에 있습니다: {db_file}")
    else:
        if (url.port or 5432) in PROD_DB_PORTS:
            out.append(f"운영 DB 포트({url.port or 5432})입니다 (개발 DB는 5433)")
        if (url.database or "") in PROD_DB_NAMES:
            out.append(f"운영 DB 이름({url.database})입니다")

    folders = {"STORAGE_DIR": s.storage_dir, "LOG_DIR": s.log_dir, "BACKUP_DIR": s.resolved_backup_dir}
    for key, path in folders.items():
        if not _inside(path, project_root) or (prod is not None and _inside(path, prod)):
            out.append(f"{key}가 개발 폴더 밖(또는 운영 폴더 안)입니다: {path}")

    if s.backend_port in PROD_BACKEND_PORTS:
        out.append(f"운영 백엔드 포트({s.backend_port})입니다")
    if s.session_cookie_name == PROD_COOKIE:
        out.append(f"운영 로그인 쿠키 이름({PROD_COOKIE})입니다 (SESSION_COOKIE_NAME)")
    if s.smtp_host or s.smtp_from or s.smtp_keychain_service:
        out.append("SMTP(메일 발송) 설정이 있습니다. 개발 환경은 실제 메일을 보내지 않습니다")
    return out


def check(s: Settings, project_root: Path) -> None:
    found = problems(s, project_root)
    if found:
        lines = "\n".join(f"  - {p}" for p in found)
        raise ProductionDataError(f"개발 환경 설정이 운영 데이터를 가리킵니다. 시작하지 않습니다.\n{lines}")


def main() -> int:  # `python -m app.ops.env_guard` — used by scripts/dev/guard.sh before anything starts
    import sys  # noqa: PLC0415

    from app.config import PROJECT_ROOT, Settings  # noqa: PLC0415

    s = Settings()
    found = problems(s, PROJECT_ROOT)
    if s.app_env not in DEV_ENVS:
        print(f"APP_ENV={s.app_env}: 개발 프로필이 아닙니다 (개발은 APP_ENV=dev)", file=sys.stderr)
        return 2
    if found:
        print("개발 환경 설정 오류:\n" + "\n".join(f"  - {p}" for p in found), file=sys.stderr)
        return 1
    url = make_url(s.resolved_database_url)
    print(f"개발 설정 확인: DB {url.get_backend_name()} {url.host or ''}:{url.port or ''}/{url.database} · 백엔드 :{s.backend_port} · 저장 {s.storage_dir}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
