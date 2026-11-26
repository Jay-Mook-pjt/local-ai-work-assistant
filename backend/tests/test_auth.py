"""PHASE C: local authentication, sessions, CSRF header, throttling, first-account setup, audit."""

from datetime import timedelta

from sqlalchemy import select

from app.core import auth
from app.models import AuditLog, User, UserSession
from tests.conftest import TEST_PASSWORD, TEST_USER


def test_everything_but_public_endpoints_needs_a_session(anon):
    for path in ("/api/meetings", "/api/projects", "/api/dashboard", "/api/settings", "/api/glossary", "/api/action-items", "/api/emails"):
        r = anon.get(path)
        assert r.status_code == 401 and r.json()["detail"] == "로그인이 필요합니다.", path
    assert anon.post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-20"}).status_code == 401
    assert anon.get("/api/health").status_code == 200
    st = anon.get("/api/auth/status").json()
    assert (st["has_users"], st["authenticated"], st["username"]) == (False, False, None) and st["setup_code_file"]


def test_state_changing_requests_need_the_csrf_header(client):
    assert client.get("/api/meetings").status_code == 200
    r = client.post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-20"}, headers={"X-Requested-With": ""})
    assert r.status_code == 403 and "요청 출처" in r.json()["detail"]
    assert client.post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-20"}).status_code == 201


def test_login_cookie_and_logout(anon, db):
    auth.create_user(db, "mook", "correct-horse-1")
    r = anon.post("/api/auth/login", json={"username": "MOOK", "password": "correct-horse-1"})  # username is case-insensitive
    assert r.status_code == 200 and r.json()["username"] == "mook"
    cookie = r.headers["set-cookie"]
    assert "lawa_session=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    token = anon.cookies.get("lawa_session")
    assert db.scalar(select(UserSession.token_hash)) != token  # only the hash is stored
    assert anon.get("/api/meetings").status_code == 200
    assert anon.post("/api/auth/logout").status_code == 204
    anon.cookies.set("lawa_session", token)  # replaying the old token after logout
    assert anon.get("/api/meetings").status_code == 401


def test_wrong_credentials_and_throttling(anon, db):
    auth.create_user(db, "mook", "correct-horse-1")
    a = anon.post("/api/auth/login", json={"username": "mook", "password": "wrong-password"})
    b = anon.post("/api/auth/login", json={"username": "nobody", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()  # same answer: no user enumeration
    for _ in range(4):  # 5 failures for "mook" in total
        anon.post("/api/auth/login", json={"username": "mook", "password": "wrong"})
    r = anon.post("/api/auth/login", json={"username": "mook", "password": "correct-horse-1"})
    assert r.status_code == 429  # locked even with the right password
    auth.create_user(db, "other", "correct-horse-1")
    assert anon.post("/api/auth/login", json={"username": "other", "password": "correct-horse-1"}).status_code == 200  # other accounts unaffected
    assert db.scalar(select(AuditLog).where(AuditLog.action == "LOGIN_FAILED")) is not None


def test_expired_and_idle_sessions(client, db):
    s = db.scalar(select(UserSession))
    s.last_seen_at = s.last_seen_at - auth.IDLE_TTL - timedelta(minutes=1)
    db.commit()
    assert client.get("/api/meetings").status_code == 401
    db.delete(s)
    db.commit()


def test_disabled_user_is_rejected(client, db):
    db.scalar(select(User).where(User.username == TEST_USER)).disabled = True
    db.commit()
    assert client.get("/api/meetings").status_code == 401


def test_first_account_needs_the_code_only_this_mac_can_read(anon, db):
    st = anon.get("/api/auth/status").json()
    path = auth.setup_code_path()
    assert path.exists() and st["setup_code_file"].endswith("setup-code.txt") and "/Users/" not in st["setup_code_file"]  # no home dir shown
    assert oct(path.stat().st_mode & 0o777) == "0o600"  # owner-only
    code = path.read_text().strip()
    body = {"username": "mook", "password": "correct-horse-1"}
    # a forged "local" address does not help — IPs are not used for this decision
    r = anon.post("/api/auth/setup", json=body | {"setup_code": "guess"}, headers={"X-Forwarded-For": "127.0.0.1"})
    assert r.status_code == 403 and "설정 코드" in r.json()["detail"]
    assert anon.post("/api/auth/setup", json={"username": "mook", "password": "short", "setup_code": code}).status_code == 422
    r = anon.post("/api/auth/setup", json=body | {"setup_code": code})
    assert r.status_code == 200 and r.json()["authenticated"] is True
    assert not path.exists()  # one-time
    assert anon.get("/api/meetings").status_code == 200
    assert anon.post("/api/auth/setup", json={"username": "x2", "password": "correct-horse-1", "setup_code": code}).status_code == 409
    assert anon.get("/api/auth/status").json()["setup_code_file"] is None


def test_throttling_is_per_account_not_per_address(anon, db):
    auth.create_user(db, "mook", "correct-horse-1")
    for i in range(5):  # rotating forged addresses does not reset the counter
        anon.post("/api/auth/login", json={"username": "mook", "password": "wrong"}, headers={"X-Forwarded-For": f"10.0.0.{i}"})
    assert anon.post("/api/auth/login", json={"username": "mook", "password": "correct-horse-1"}, headers={"X-Forwarded-For": "10.9.9.9"}).status_code == 429


def test_password_change_signs_out_everywhere(client):
    assert client.post("/api/auth/password", json={"current_password": "nope", "new_password": "new-password-1"}).status_code == 403
    assert client.post("/api/auth/password", json={"current_password": TEST_PASSWORD, "new_password": "new-password-1"}).status_code == 204
    assert client.get("/api/meetings").status_code == 401
    assert client.post("/api/auth/login", json={"username": TEST_USER, "password": "new-password-1"}).status_code == 200


def test_password_hashing():
    h = auth.hash_password("correct-horse-1")
    assert h.startswith("scrypt$") and "correct-horse-1" not in h and h != auth.hash_password("correct-horse-1")  # salted
    assert auth.verify_password("correct-horse-1", h) and not auth.verify_password("correct-horse-2", h)
    assert not auth.verify_password("x", "garbage")


def test_login_and_logout_are_audited(client, db):
    client.post("/api/auth/logout")
    actions = [a for (a,) in db.execute(select(AuditLog.action).order_by(AuditLog.at))]
    assert "LOGIN" in actions and "LOGOUT" in actions


def test_every_api_route_needs_a_session(anon):
    """PI-9: every /api route (including the Project Intelligence ones) answers 401 without a login, except the public ones."""
    import re

    from app.main import app

    public = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/auth/setup"}
    checked = 0
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api") or path in public or path.startswith("/api/auth/"):
            continue
        url = re.sub(r"\{[^}]+\}", "0" * 32, path)
        for m in sorted(k.upper() for k in ops if k in ("get", "post", "put", "patch", "delete")):
            res = anon.request(m, url, headers={"X-Requested-With": "lawa"}, json={})
            assert res.status_code == 401, (m, path, res.status_code)
            checked += 1
    assert checked > 100
