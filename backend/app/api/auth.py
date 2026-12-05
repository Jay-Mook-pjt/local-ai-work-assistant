"""Login / logout / first-time setup (PHASE C)."""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import DB
from app.core import audit
from app.core import auth as core
from app.core import access
from app.core.security import client_ip, current_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


class SetupIn(Credentials):
    setup_code: str = Field(min_length=1, max_length=64)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class AuthStatus(BaseModel):
    has_users: bool
    authenticated: bool
    username: str | None = None
    # No account yet: the first one needs the code in this file on the Mac mini (or the CLI).
    setup_code_file: str | None = None


def _display_path(p) -> str:
    """Shown to unauthenticated visitors: relative to the project folder (no home directory / account name)."""
    from app.config import PROJECT_ROOT  # noqa: PLC0415

    try:
        return str(p.resolve().relative_to(PROJECT_ROOT.resolve()))
    except ValueError:
        return f"(LOG_DIR)/{p.name}"


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(core.cookie_name(), token, max_age=int(core.SESSION_TTL.total_seconds()), httponly=True, samesite="strict", path="/")


@router.get("/status", response_model=AuthStatus)
@access.policy("public")
def status(request: Request, db: DB) -> AuthStatus:
    u = core.user_for_token(db, request.cookies.get(core.cookie_name()))
    has = core.has_users(db)
    code_file = None if has else _display_path(core.ensure_setup_code())
    return AuthStatus(has_users=has, authenticated=u is not None, username=u.username if u else None, setup_code_file=code_file)


@router.post("/setup", response_model=AuthStatus)
@access.policy("public")
def setup(body: SetupIn, request: Request, response: Response, db: DB) -> AuthStatus:
    """Creates the FIRST account only, with the one-time code that only this Mac can read."""
    ip = client_ip(request)
    if core.has_users(db):
        raise HTTPException(409, "이미 계정이 있습니다. 로그인하세요.")
    core.ensure_setup_code()
    if not core.check_setup_code(body.setup_code):
        audit.record(db, "SETUP_FAILED", actor="anonymous", detail={"reason": "wrong setup code"}, ip=ip)
        raise HTTPException(403, "설정 코드가 올바르지 않습니다. Mac mini의 logs/setup-code.txt에 있는 코드를 입력하세요.")
    try:
        u = core.create_user(db, body.username, body.password)
        _, token = core.login(db, body.username, body.password, ip=ip, user_agent=request.headers.get("user-agent", ""))
    except core.AuthError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    core.clear_setup_code()
    _set_cookie(response, token)
    audit.record(db, "SETUP", actor=u.username, target_type="user", target_id=u.id, ip=ip)
    return AuthStatus(has_users=True, authenticated=True, username=u.username)


@router.post("/login", response_model=AuthStatus)
@access.policy("public")
def login(body: Credentials, request: Request, response: Response, db: DB) -> AuthStatus:
    ip = client_ip(request)
    try:
        u, token = core.login(db, body.username, body.password, ip=ip, user_agent=request.headers.get("user-agent", ""))
    except core.AuthError as exc:
        audit.record(db, "LOGIN_FAILED", actor=body.username.strip()[:50] or "anonymous", detail={"reason": str(exc)}, ip=ip)
        raise HTTPException(exc.status_code, str(exc)) from exc
    _set_cookie(response, token)
    audit.record(db, "LOGIN", actor=u.username, target_type="user", target_id=u.id, ip=ip)
    return AuthStatus(has_users=True, authenticated=True, username=u.username)


@router.post("/logout", status_code=204)
@access.policy("public")
def logout(request: Request, response: Response, db: DB) -> Response:
    u = current_user(request)
    core.logout(db, request.cookies.get(core.cookie_name()))
    response = Response(status_code=204)
    response.delete_cookie(core.cookie_name(), path="/")
    audit.record(db, "LOGOUT", actor=u.username if u else "anonymous", ip=client_ip(request))
    return response


@router.post("/password", status_code=204)
@access.policy("login")
def change_password(body: PasswordChange, request: Request, db: DB) -> Response:
    u = current_user(request)
    if u is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    user = db.merge(u)
    try:
        core.change_password(db, user, body.current_password, body.new_password)
    except core.AuthError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, "PASSWORD_CHANGED", actor=user.username, target_type="user", target_id=user.id, ip=client_ip(request))
    resp = Response(status_code=204)
    resp.delete_cookie(core.cookie_name(), path="/")
    return resp
