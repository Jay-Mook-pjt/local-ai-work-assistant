"""SI-K administration API (system ADMIN only — enforced by the app-level guard through each route's policy).

Users, organisations, the approval policy and database backups. Nothing is deleted: accounts and organisations are
switched off; backups are created, listed and previewed. Restoring is a manual task with the app stopped."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DB
from app.core import access
from app.core.security import audit_request, current_user
from app.models import Organization, User
from app.services import admin

router = APIRouter(prefix="/api/admin", tags=["admin"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Role = Literal["ADMIN", "PM", "PL", "MEMBER"]


def _err(exc: admin.AdminError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


# ---- users -----------------------------------------------------------------------------------------------


class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=2, max_length=50)
    password: str = Field(min_length=1, max_length=200)
    role: Role = "MEMBER"
    display_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=200)
    organization_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class UserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    display_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=200)
    organization_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    disabled: bool | None = None


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=200)


def _user(db, uid: str) -> User:
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "사용자를 찾을 수 없습니다.")
    return u


@router.get("/users")
@access.policy("admin")
def list_users(db: DB) -> list[dict]:
    return admin.list_users(db)


@router.post("/users", status_code=201)
@access.policy("admin")
def create_user(body: UserIn, db: DB, request: Request) -> dict:
    try:
        u = admin.create_user(db, username=body.username, password=body.password, role=body.role, display_name=body.display_name, email=body.email,
                              organization_id=body.organization_id)
    except admin.AdminError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "USER_CREATE", target_type="user", target_id=u.id, detail={"username": u.username, "role": u.role})  # never the password
    return admin.user_out(db, u)


@router.patch("/users/{uid}")
@access.policy("admin")
def patch_user(uid: Hex, body: UserPatch, db: DB, request: Request) -> dict:
    u = _user(db, uid)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    if "role" in fields and fields["role"] is None:
        raise HTTPException(422, "역할을 선택하세요.")
    if "disabled" in fields and fields["disabled"] is None:
        raise HTTPException(422, "사용 여부를 선택하세요.")
    before = {"role": u.role, "disabled": bool(u.disabled)}
    try:
        changed = admin.update_user(db, u, current_user(request), fields)
    except admin.AdminError as exc:
        db.rollback()
        raise _err(exc) from exc
    if changed:
        audit_request(db, request, "USER_UPDATE", target_type="user", target_id=u.id,
                      detail={"username": u.username, "fields": changed, "before": before, "after": {"role": u.role, "disabled": bool(u.disabled)}})
    return admin.user_out(db, u)


@router.post("/users/{uid}/password")
@access.policy("admin")
def reset_password(uid: Hex, body: PasswordIn, db: DB, request: Request) -> dict:
    u = _user(db, uid)
    try:
        admin.reset_password(db, u, body.password)
    except admin.AdminError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "PASSWORD_RESET", target_type="user", target_id=u.id, detail={"username": u.username})
    return {"status": "ok", "message": f"{u.username}의 비밀번호를 바꿨습니다. 그 사용자는 모든 기기에서 로그아웃됩니다."}


# ---- organisations ------------------------------------------------------------------------------------------


class OrgIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=50)
    parent_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class OrgPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=50)
    parent_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    active: bool | None = None


@router.get("/organizations")
@access.policy("admin")
def list_orgs(db: DB) -> list[dict]:
    return admin.list_orgs(db)


@router.post("/organizations", status_code=201)
@access.policy("admin")
def create_org(body: OrgIn, db: DB, request: Request) -> dict:
    try:
        o = admin.create_org(db, name=body.name, code=body.code, parent_id=body.parent_id)
    except admin.AdminError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "ORG_CREATE", target_type="organization", target_id=o.id, detail={"name": o.name, "code": o.code})
    return admin.org_out(db, o)


@router.patch("/organizations/{oid}")
@access.policy("admin")
def patch_org(oid: Hex, body: OrgPatch, db: DB, request: Request) -> dict:
    o = db.get(Organization, oid)
    if o is None:
        raise HTTPException(404, "조직을 찾을 수 없습니다.")
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    if ("name" in fields and fields["name"] is None) or ("active" in fields and fields["active"] is None):
        raise HTTPException(422, "값을 입력하세요.")
    try:
        changed = admin.update_org(db, o, fields)
    except admin.AdminError as exc:
        db.rollback()
        raise _err(exc) from exc
    if changed:
        audit_request(db, request, "ORG_UPDATE", target_type="organization", target_id=o.id, detail={"name": o.name, "fields": changed})
    return admin.org_out(db, o)


# ---- approval policy -------------------------------------------------------------------------------------------


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pl_can_approve_requirements: bool | None = None
    no_self_approval: bool | None = None


def _policy_out(values: dict[str, bool]) -> dict:
    return {"values": values, "items": [{"key": k, "label": access.POLICY_LABEL[k], "value": values[k], "default": access.POLICY_DEFAULT[k]}
                                        for k in access.POLICY_DEFAULT]}


@router.get("/approval-policy")
@access.policy("admin")
def get_policy(db: DB) -> dict:
    return _policy_out(access.approval_policy(db))


@router.put("/approval-policy")
@access.policy("admin")
def put_policy(body: PolicyIn, db: DB, request: Request) -> dict:
    before = access.approval_policy(db)
    after = admin.set_policy(db, {k: v for k, v in body.model_dump().items() if v is not None})
    if after != before:
        audit_request(db, request, "APPROVAL_POLICY", target_type="setting", target_id=access.POLICY_KEY, detail={"before": before, "after": after})
    return _policy_out(after)


# ---- backups -----------------------------------------------------------------------------------------------------

BackupName = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.(db|dump)$")]


@router.get("/backups")
@access.policy("admin")
def list_backups() -> dict:
    try:
        from app.config import PROJECT_ROOT  # noqa: PLC0415

        d = admin.backup_dir()
        shown = str(d.relative_to(PROJECT_ROOT)) if d.is_relative_to(PROJECT_ROOT) else str(d)  # SI-L: BACKUP_DIR may be elsewhere
        return {"directory": shown, "backups": admin.list_backups()}
    except admin.AdminError as exc:
        raise _err(exc) from exc


@router.post("/backups", status_code=201)
@access.policy("admin")
def create_backup(db: DB, request: Request) -> dict:
    try:
        b = admin.create_backup()
    except admin.AdminError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "BACKUP_CREATE", target_type="backup", target_id=b["name"], detail={"size": b["size"]})
    return b


@router.get("/backups/{name}/preview")
@access.policy("admin")
def preview_restore(name: BackupName, db: DB, request: Request) -> dict:
    """Compares the backup with the live database (read-only). The app never restores by itself."""
    try:
        out = admin.restore_preview(name)
    except admin.AdminError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "BACKUP_PREVIEW", target_type="backup", target_id=name, detail={"integrity": out["integrity"], "changed_tables": out["changed_tables"]})
    return out
