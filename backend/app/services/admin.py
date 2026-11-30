"""SI-K administration: user accounts, organisations, the approval policy and database backups.

Nothing here deletes data: users and organisations are switched off (disabled / deleted_at), backups are only
created and inspected. Restoring a backup is NOT done by the app (it would replace every record while the app
runs); the preview compares a backup with the live database and the restore steps are a manual, stopped-app task.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import access, auth
from app.models import AppSetting, Organization, ProjectMember, User, UserSession, utcnow


class AdminError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _line(v: str | None, n: int) -> str | None:
    return " ".join(str(v or "").split())[:n] or None


# ---- users -------------------------------------------------------------------------------------------

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def user_out(db: Session, u: User) -> dict:
    org = db.get(Organization, u.organization_id) if u.organization_id else None
    n = db.scalar(select(func.count()).select_from(ProjectMember).where(ProjectMember.user_id == u.id, ProjectMember.left_at.is_(None))) or 0
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "email": u.email, "system_role": access.system_role(u),
            "role_label": access.ROLE_LABEL.get(access.system_role(u), ""), "organization_id": u.organization_id,
            "organization_name": org.name if org else None, "disabled": bool(u.disabled), "projects": n,
            "created_at": u.created_at.isoformat(), "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}


def list_users(db: Session) -> list[dict]:
    return [user_out(db, u) for u in db.scalars(select(User).order_by(User.disabled, User.username))]


def _org_ok(db: Session, org_id: str | None) -> None:
    if org_id:
        o = db.get(Organization, org_id)
        if o is None or o.deleted_at is not None:
            raise AdminError("조직을 찾을 수 없습니다.", 404)


def _email(v: str | None) -> str | None:
    v = _line(v, 200)
    if v and not EMAIL.match(v):
        raise AdminError("이메일 주소 형식이 올바르지 않습니다.", 422)
    return v


def create_user(db: Session, *, username: str, password: str, role: str, display_name: str | None, email: str | None,
                organization_id: str | None) -> User:
    """The administrator types the first password; the user changes it after signing in (설정 → 비밀번호)."""
    if role not in access.SYSTEM_ROLES:
        raise AdminError(f"알 수 없는 역할입니다: {role}", 422)
    _org_ok(db, organization_id)
    em = _email(email)
    try:
        u = auth.create_user(db, username, password, role=role)
    except auth.AuthError as exc:
        raise AdminError(str(exc), exc.status_code) from exc
    u.display_name, u.email, u.organization_id = _line(display_name, 100), em, organization_id
    db.commit()
    return u


def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN", User.disabled.is_(False))) or 0


def update_user(db: Session, u: User, me: User, fields: dict) -> list[str]:
    """Role, name, e-mail, organisation, disabled. The last active ADMIN can be neither demoted nor disabled, and nobody disables themself."""
    changed = []
    if "role" in fields and fields["role"] != access.system_role(u):
        if fields["role"] not in access.SYSTEM_ROLES:
            raise AdminError(f"알 수 없는 역할입니다: {fields['role']}", 422)
        if u.role == "ADMIN" and not u.disabled and _active_admins(db) <= 1:
            raise AdminError("마지막 관리자의 역할은 바꿀 수 없습니다. 다른 관리자를 먼저 지정하세요.", 409)
        u.role = fields["role"]
        changed.append("role")
    if "disabled" in fields and bool(fields["disabled"]) != bool(u.disabled):
        if fields["disabled"]:
            if u.id == me.id:
                raise AdminError("자기 계정은 사용 중지할 수 없습니다.", 409)
            if u.role == "ADMIN" and _active_admins(db) <= 1:
                raise AdminError("마지막 관리자는 사용 중지할 수 없습니다.", 409)
        u.disabled = bool(fields["disabled"])
        changed.append("disabled")
    if "display_name" in fields:
        u.display_name = _line(fields["display_name"], 100)
        changed.append("display_name")
    if "email" in fields:
        u.email = _email(fields["email"])
        changed.append("email")
    if "organization_id" in fields:
        _org_ok(db, fields["organization_id"])
        u.organization_id = fields["organization_id"]
        changed.append("organization_id")
    db.commit()
    return changed


def reset_password(db: Session, u: User, password: str) -> None:
    """A new password set by the administrator; the user is signed out everywhere (as with their own change)."""
    try:
        auth.validate_new(u.username, password)
    except auth.AuthError as exc:
        raise AdminError(str(exc), exc.status_code) from exc
    u.password_hash = auth.hash_password(password)
    db.execute(delete(UserSession).where(UserSession.user_id == u.id))
    db.commit()


# ---- organisations --------------------------------------------------------------------------------------


def org_out(db: Session, o: Organization) -> dict:
    n = db.scalar(select(func.count()).select_from(User).where(User.organization_id == o.id)) or 0
    return {"id": o.id, "name": o.name, "code": o.code, "parent_id": o.parent_id, "active": o.deleted_at is None, "users": n,
            "created_at": o.created_at.isoformat()}


def list_orgs(db: Session) -> list[dict]:
    return [org_out(db, o) for o in db.scalars(select(Organization).order_by(Organization.deleted_at.is_not(None), Organization.name))]


def _parent_ok(db: Session, o: Organization | None, parent_id: str | None) -> None:
    if not parent_id:
        return
    p = db.get(Organization, parent_id)
    if p is None or p.deleted_at is not None:
        raise AdminError("상위 조직을 찾을 수 없습니다.", 404)
    seen, cur = set(), p
    while cur is not None:  # the new parent may not be the organisation itself or one of its children
        if o is not None and cur.id == o.id:
            raise AdminError("자기 자신이나 하위 조직을 상위 조직으로 지정할 수 없습니다.", 422)
        if cur.id in seen:
            break
        seen.add(cur.id)
        cur = db.get(Organization, cur.parent_id) if cur.parent_id else None


def _code_ok(db: Session, code: str | None, own_id: str | None = None) -> None:
    if code and db.scalar(select(Organization.id).where(Organization.code == code, Organization.id != (own_id or ""))):
        raise AdminError("이미 쓰고 있는 조직 코드입니다.", 409)


def create_org(db: Session, *, name: str, code: str | None, parent_id: str | None) -> Organization:
    name_ = _line(name, 200)
    if not name_:
        raise AdminError("조직 이름을 입력하세요.", 422)
    code_ = _line(code, 50)
    _code_ok(db, code_)
    _parent_ok(db, None, parent_id)
    o = Organization(name=name_, code=code_, parent_id=parent_id or None)
    db.add(o)
    db.commit()
    return o


def update_org(db: Session, o: Organization, fields: dict) -> list[str]:
    changed = []
    if "name" in fields:
        n = _line(fields["name"], 200)
        if not n:
            raise AdminError("조직 이름을 입력하세요.", 422)
        o.name = n
        changed.append("name")
    if "code" in fields:
        c = _line(fields["code"], 50)
        _code_ok(db, c, o.id)
        o.code = c
        changed.append("code")
    if "parent_id" in fields:
        _parent_ok(db, o, fields["parent_id"])
        o.parent_id = fields["parent_id"] or None
        changed.append("parent_id")
    if "active" in fields and bool(fields["active"]) != (o.deleted_at is None):
        o.deleted_at = None if fields["active"] else utcnow()  # switched off, never deleted (users keep the link)
        changed.append("active")
    db.commit()
    return changed


# ---- approval policy -------------------------------------------------------------------------------------


def set_policy(db: Session, values: dict[str, bool]) -> dict[str, bool]:
    cur = access.approval_policy(db)
    new = cur | {k: bool(v) for k, v in values.items() if k in access.POLICY_DEFAULT}
    row = db.get(AppSetting, access.POLICY_KEY)
    if row is None:
        db.add(AppSetting(key=access.POLICY_KEY, value=json.dumps(new)))
    else:
        row.value = json.dumps(new)
    db.commit()
    return new


# ---- backups -----------------------------------------------------------------------------------------------
# SQLite: a .db copy (SQLite backup API). PostgreSQL (SI-L): a .dump (pg_dump custom format). Either kind is
# listed and previewed; the preview of a .dump restores it into a temporary database that is removed afterwards.

BACKUP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.(db|dump)$")


def _is_sqlite() -> bool:
    return get_settings().resolved_database_url.startswith("sqlite")


def db_path() -> Path:
    url = get_settings().resolved_database_url
    if not url.startswith("sqlite:///"):
        raise AdminError("SQLite 데이터베이스 파일이 아닙니다.", 409)
    return Path(url[len("sqlite:///"):])


def backup_dir() -> Path:
    return get_settings().resolved_backup_dir


def _kind(name: str) -> str:
    if "-manual-" in name:
        return "MANUAL"
    if "-daily-" in name:
        return "DAILY"
    if "-before-" in name:
        return "MIGRATION"
    return "OTHER"


def list_backups() -> list[dict]:
    d = backup_dir()
    if not d.is_dir():
        return []
    out = []
    for p in d.iterdir():
        if p.is_file() and BACKUP_NAME.match(p.name) and not p.is_symlink():
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "modified_at": datetime.fromtimestamp(st.st_mtime, UTC).isoformat(), "kind": _kind(p.name),
                        "format": "POSTGRESQL" if p.suffix == ".dump" else "SQLITE"})
    return sorted(out, key=lambda b: (b["modified_at"], b["name"]), reverse=True)


def _engine():
    from app.db.session import engine  # noqa: PLC0415

    return engine


def create_backup(label: str = "manual") -> dict:
    """A consistent copy while the app is running, checked after writing."""
    d = backup_dir()
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if not _is_sqlite():
        return _create_pg_backup(d, label, stamp)
    src_path = db_path()
    dest = d / f"{src_path.stem}-{label}-{stamp}.db"
    if dest.exists():
        raise AdminError("같은 시각의 백업이 이미 있습니다. 잠시 뒤 다시 시도하세요.", 409)
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(dest)
        try:
            with dst:
                src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file (no -wal/-shm beside it); the app sets WAL again when it opens a restored copy
            ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    if ok != "ok":
        raise AdminError(f"백업 파일 검사에 실패했습니다: {ok}", 500)
    return next(b for b in list_backups() if b["name"] == dest.name)


def _create_pg_backup(d: Path, label: str, stamp: str) -> dict:
    import subprocess  # noqa: PLC0415

    from app.db import migrate  # noqa: PLC0415

    url = _engine().url
    dest = d / f"{url.database}-{label}-{stamp}.dump"
    if dest.exists():
        raise AdminError("같은 시각의 백업이 이미 있습니다. 잠시 뒤 다시 시도하세요.", 409)
    args, env = migrate.pg_env(url)
    r = subprocess.run([migrate.pg_tool("pg_dump"), *args, "-Fc", "-f", str(dest)], env=env, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        dest.unlink(missing_ok=True)  # our own incomplete file
        raise AdminError(f"pg_dump가 실패했습니다: {r.stderr.strip()[:300]}", 500)
    chk = subprocess.run([migrate.pg_tool("pg_restore"), "--list", str(dest)], capture_output=True, text=True, timeout=120)
    if chk.returncode != 0:
        raise AdminError(f"백업 파일 검사에 실패했습니다: {chk.stderr.strip()[:300]}", 500)
    return next(b for b in list_backups() if b["name"] == dest.name)


def _backup_file(name: str) -> Path:
    if not BACKUP_NAME.match(name):
        raise AdminError("백업 파일 이름이 올바르지 않습니다.", 422)
    d = backup_dir().resolve()
    p = (d / name).resolve()
    if p.parent != d or not p.is_file() or p.is_symlink():
        raise AdminError("백업 파일을 찾을 수 없습니다.", 404)
    return p


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}  # names come from the file's own catalogue


def _version(conn: sqlite3.Connection) -> int | None:
    try:
        return conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    except sqlite3.DatabaseError:
        return None


def _engine_counts(eng) -> tuple[dict[str, int], int | None]:
    """Row counts of every table (FTS5 shadow tables excluded) and the schema version, through SQLAlchemy."""
    from sqlalchemy import inspect, text  # noqa: PLC0415

    with eng.connect() as conn:
        names = [n for n in inspect(conn).get_table_names() if not n.startswith("chunks_fts_") and not n.startswith("sqlite_")]
        counts = {n: conn.execute(text(f'SELECT COUNT(*) FROM "{n}"')).scalar() for n in names}  # names come from the database's own catalogue
        v = conn.execute(text("SELECT MAX(version) FROM schema_version")).scalar() if "schema_version" in names else None
    return counts, v


def _sqlite_backup_counts(p: Path) -> tuple[str, dict[str, int], int | None]:
    b = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        try:
            integrity = b.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            raise AdminError(f"SQLite 데이터베이스 파일이 아닙니다: {exc}", 422) from exc
        counts = {k: v for k, v in _counts(b).items() if not k.startswith("chunks_fts_")}
        return integrity, counts, _version(b)
    finally:
        b.close()


def _pg_backup_counts(p: Path) -> tuple[str, dict[str, int], int | None]:
    """Restores the dump into a temporary database of our own, counts, and drops that database again."""
    import secrets  # noqa: PLC0415
    import subprocess  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from app.db import migrate  # noqa: PLC0415

    live = _engine()
    if live.dialect.name != "postgresql":
        raise AdminError("PostgreSQL 백업(.dump)은 PostgreSQL로 실행 중일 때 미리 볼 수 있습니다.", 409)
    tmp = f"{live.url.database}_preview_{secrets.token_hex(4)}"
    admin_url = live.url.set(database="postgres")
    maint = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with maint.connect() as c:
            c.execute(text(f'CREATE DATABASE "{tmp}"'))  # name made here: letters, digits and _ only
        try:
            args, env = migrate.pg_env(live.url.set(database=tmp))
            r = subprocess.run([migrate.pg_tool("pg_restore"), *args, "--no-owner", "--exit-on-error", str(p)], env=env, capture_output=True, text=True,
                               timeout=900)
            if r.returncode != 0:
                return f"복원 실패: {r.stderr.strip()[:200]}", {}, None
            te = create_engine(live.url.set(database=tmp))
            try:
                counts, v = _engine_counts(te)
            finally:
                te.dispose()
            return "ok", counts, v
        finally:
            with maint.connect() as c:
                c.execute(text(f'DROP DATABASE IF EXISTS "{tmp}" WITH (FORCE)'))  # only the temporary database made above
    finally:
        maint.dispose()


def restore_preview(name: str) -> dict:
    """Read-only comparison of a backup with the live database. The live database is never changed."""
    p = _backup_file(name)
    integrity, bc, bv = _pg_backup_counts(p) if p.suffix == ".dump" else _sqlite_backup_counts(p)
    lc, lv = _engine_counts(_engine())
    tables = [{"table": t, "backup": bc.get(t), "current": lc.get(t), "difference": (bc.get(t) or 0) - (lc.get(t) or 0)}
              for t in sorted(set(bc) | set(lc))]
    changed = [t for t in tables if t["backup"] != t["current"]]
    lost = sum(max(0, (t["current"] or 0) - (t["backup"] or 0)) for t in tables)
    pg_live = not _is_sqlite()
    if p.suffix == ".dump":
        steps = ["앱(백엔드·워커)을 모두 멈춥니다.", "지금 DB를 한 번 더 백업합니다(관리 화면 ‘지금 백업’ 또는 scripts/backup.sh).",
                 f"pg_restore --clean --if-exists --no-owner -d <DB 이름> backups/{p.name} 로 복원합니다(docs/DEPLOY.md ‘복원’).",
                 "앱을 시작하고 상태 화면과 주요 화면을 확인합니다."]
    elif pg_live:
        steps = ["이 백업은 SQLite 파일입니다. 지금 앱은 PostgreSQL로 실행 중이라 바로 복원할 수 없습니다.",
                 "SQLite로 되돌리거나(.env의 DATABASE_URL), 이 파일을 PostgreSQL로 옮기는 이전 도구(python -m app.db.transfer)를 씁니다(docs/DEPLOY.md)."]
    else:
        steps = ["앱(백엔드·워커)을 모두 멈춥니다.", "지금 DB를 한 번 더 백업합니다(되돌릴 수 있게).",
                 f"backups/{p.name} 을 {db_path().name} 자리에 복사합니다(같은 이름의 -wal, -shm 파일은 옮겨 둡니다).",
                 "앱을 시작하고 상태 화면과 주요 화면을 확인합니다."]
    return {"name": p.name, "size": p.stat().st_size, "integrity": integrity, "backup_schema_version": bv, "current_schema_version": lv,
            "tables": tables, "changed_tables": len(changed), "rows_only_in_current": lost,
            "warnings": [w for w in (
                "백업 파일 검사에 실패했습니다. 이 백업으로 복원하지 마세요." if integrity != "ok" else None,
                f"백업 이후 생긴 기록 약 {lost}건은 복원하면 사라집니다." if lost and integrity == "ok" else None,
                "백업의 DB 구조 버전이 현재보다 낮습니다. 복원 후 앱을 시작하면 마이그레이션이 다시 적용됩니다." if bv is not None and lv is not None and bv < lv else None,
                "백업에 없는 테이블이 있습니다. 복원 후 앱을 시작하면 새로 만들어집니다." if bc and set(lc) - set(bc) else None,
                "백업과 지금 DB의 종류(SQLite / PostgreSQL)가 다릅니다." if (p.suffix == ".dump") != pg_live else None,
            ) if w],
            "steps": steps}
