"""Local authentication (PHASE C).

* Passwords: hashlib.scrypt (standard library), per-user salt, constant-time compare.
* Sessions: random 32-byte token in an HttpOnly, SameSite=Strict cookie; only its SHA-256 is stored.
  Expire after 7 days, or after 12 hours without use.
* Login throttling: 5 failures for one username → that username is locked for 60 s.
* The first account needs a one-time setup code that only this Mac can read
  (logs/setup-code.txt, owner-only permissions) — or the CLI below. Client IP addresses are
  NOT used for any decision: behind the Next.js proxy every request comes from 127.0.0.1 and a
  client-supplied X-Forwarded-For is passed through unchanged (verified in PHASE C), so an IP
  check could be bypassed by any LAN client.

CLI:  .venv/bin/python -m app.core.auth create-user <username>     (password prompted, or $LAWA_PASSWORD)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import User, UserSession

COOKIE = "lawa_session"  # default; the name in use is cookie_name() (SESSION_COOKIE_NAME)


def cookie_name() -> str:
    from app.config import get_settings  # noqa: PLC0415

    return get_settings().session_cookie_name


CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "lawa"
SESSION_TTL = timedelta(days=7)
IDLE_TTL = timedelta(hours=12)
TOUCH_EVERY = timedelta(minutes=5)
MIN_PASSWORD = 8
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MAX_FAILURES, LOCK_SECONDS = 5, 60


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.status_code = status_code


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b(salt)}${b(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, base64.b64decode(digest))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def validate_new(username: str, password: str) -> tuple[str, str]:
    username = username.strip()
    if not (2 <= len(username) <= 50) or not username.replace("_", "").replace("-", "").replace(".", "").isalnum():
        raise AuthError("사용자 이름은 2~50자의 영문·숫자·한글과 - _ . 만 사용할 수 있습니다.", 422)
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 합니다.", 422)
    return username, password


def has_users(db: Session) -> bool:
    return (db.scalar(select(func.count()).select_from(User)) or 0) > 0


def create_user(db: Session, username: str, password: str, role: str | None = None) -> User:
    """The first account is the administrator (it set the system up); later ones default to MEMBER (SI-C)."""
    username, password = validate_new(username, password)
    if db.scalar(select(User.id).where(func.lower(User.username) == username.lower())):
        raise AuthError("이미 있는 사용자 이름입니다.", 409)
    if role is None:
        role = "MEMBER" if has_users(db) else "ADMIN"
    if role not in ("ADMIN", "PM", "PL", "MEMBER"):
        raise AuthError(f"알 수 없는 역할입니다: {role}", 422)
    u = User(username=username, password_hash=hash_password(password), role=role)
    db.add(u)
    db.commit()
    return u


# ---- throttling (per username; IPs are not trustworthy here) ----------------------------------

_failures: dict[str, list[float]] = {}
_lock = threading.Lock()


def _check_throttle(key: str) -> None:
    with _lock:
        recent = [t for t in _failures.get(key, []) if time.monotonic() - t < LOCK_SECONDS]
        _failures[key] = recent
        if len(recent) >= MAX_FAILURES:
            raise AuthError(f"로그인 실패가 많아 이 계정이 {LOCK_SECONDS}초 동안 잠겼습니다. 잠시 후 다시 시도하세요.", 429)


def _record_failure(key: str) -> None:
    with _lock:
        _failures.setdefault(key, []).append(time.monotonic())


# ---- first-account setup code ---------------------------------------------------------------


def setup_code_path() -> Path:
    from app.config import get_settings  # noqa: PLC0415

    return get_settings().log_dir / "setup-code.txt"


def ensure_setup_code() -> Path:
    """Creates the one-time code (readable only by this Mac's user) if there is none yet."""
    p = setup_code_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        code = "-".join(secrets.token_hex(3) for _ in range(3))  # e.g. 3fa2c1-09bd4e-77a0f2
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(code + "\n")
    return p


def check_setup_code(code: str) -> bool:
    p = setup_code_path()
    return p.exists() and hmac.compare_digest(p.read_text().strip(), code.strip())


def clear_setup_code() -> None:
    setup_code_path().unlink(missing_ok=True)


def reset_throttle() -> None:  # tests
    with _lock:
        _failures.clear()


# ---- sessions -----------------------------------------------------------------------------------


def login(db: Session, username: str, password: str, *, ip: str, user_agent: str = "") -> tuple[User, str]:
    """Returns (user, token). The same message for unknown user and wrong password."""
    key = username.strip().lower()
    _check_throttle(key)
    u = db.scalar(select(User).where(func.lower(User.username) == key))
    if u is None or u.disabled or not verify_password(password, u.password_hash):
        _record_failure(key)
        raise AuthError("사용자 이름 또는 비밀번호가 올바르지 않습니다.")
    token = secrets.token_urlsafe(32)
    now = _now()
    db.add(UserSession(user_id=u.id, token_hash=_token_hash(token), expires_at=now + SESSION_TTL, last_seen_at=now, ip=ip, user_agent=user_agent[:300]))
    u.last_login_at = now
    db.execute(delete(UserSession).where(UserSession.user_id == u.id, UserSession.expires_at < now))  # tidy expired ones
    db.commit()
    return u, token


def user_for_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    s = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    now = _now()
    if s is None or s.expires_at <= now or s.last_seen_at + IDLE_TTL <= now:
        return None
    u = db.get(User, s.user_id)
    if u is None or u.disabled:
        return None
    if now - s.last_seen_at > TOUCH_EVERY:
        s.last_seen_at = now
        db.commit()
    return u


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()


def change_password(db: Session, user: User, old: str, new: str) -> None:
    if not verify_password(old, user.password_hash):
        raise AuthError("현재 비밀번호가 올바르지 않습니다.", 403)
    validate_new(user.username, new)
    user.password_hash = hash_password(new)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))  # sign out everywhere
    db.commit()


def main(argv: list[str]) -> int:  # pragma: no cover - CLI
    import getpass  # noqa: PLC0415

    from app.db.session import SessionLocal, init_db  # noqa: PLC0415

    if len(argv) != 2 or argv[0] != "create-user":
        print(__doc__)
        return 2
    password = os.environ.get("LAWA_PASSWORD") or getpass.getpass("비밀번호: ")
    init_db()
    with SessionLocal() as db:
        try:
            u = create_user(db, argv[1], password)
        except AuthError as exc:
            print(f"실패: {exc}")
            return 1
    clear_setup_code()
    print(f"사용자를 만들었습니다: {u.username}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
