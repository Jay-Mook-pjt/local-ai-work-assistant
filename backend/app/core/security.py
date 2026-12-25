"""Request guard (PHASE C): every /api request needs a valid session, except the few public
endpoints; state-changing requests must also carry `X-Requested-With: lawa` (CSRF defence:
a form or script on another site cannot add that header to a request to this origin)."""

from __future__ import annotations

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core import auth
from app.db.session import SessionLocal

PUBLIC = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/setup"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def client_ip(request: Request) -> str:
    """Best-effort address for the AUDIT LOG ONLY — never for access decisions: behind the
    Next.js proxy every request arrives from 127.0.0.1 and X-Forwarded-For is whatever the
    client sent (verified in PHASE C)."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def current_user(request: Request):
    return getattr(request.state, "user", None)


def actor(request: Request) -> str:
    u = current_user(request)
    return u.username if u else "anonymous"


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api"):
            return await call_next(request)
        if request.method not in SAFE_METHODS and request.headers.get(auth.CSRF_HEADER, "").lower() != auth.CSRF_VALUE:
            return JSONResponse({"detail": "허용되지 않은 요청입니다 (요청 출처 확인 실패)."}, status_code=403)
        with SessionLocal() as db:
            user = auth.user_for_token(db, request.cookies.get(auth.cookie_name()))
            if user is not None:
                db.expunge(user)
        request.state.user = user
        if user is None and path not in PUBLIC:
            return JSONResponse({"detail": "로그인이 필요합니다."}, status_code=401)
        return await call_next(request)


def audit_request(db, request: Request, action: str, **kw) -> None:
    """Audit entry for the current request's user and address."""
    from app.core import audit  # noqa: PLC0415

    audit.record(db, action, actor=actor(request), ip=client_ip(request), **kw)
