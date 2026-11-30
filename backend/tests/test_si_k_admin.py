"""SI-K administration: users, organisations, approval policy, backups (create, list, restore preview — never a restore)."""

from __future__ import annotations

import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, User, UserSession
from app.services import admin
from tests.conftest import login
from tests.test_si_access import user_client

PW = "new-user-pass-1"


@pytest.fixture(autouse=True)
def empty_backup_folder():
    """The test database's own backups folder (inside the pytest temp dir) starts empty."""
    d = admin.backup_dir()
    assert "lawa-test-" in str(d)  # never the real database/backups
    shutil.rmtree(d, ignore_errors=True)
    yield
    shutil.rmtree(d, ignore_errors=True)


def _new(client, username="hong", **kw):
    r = client.post("/api/admin/users", json={"username": username, "password": PW} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def test_admin_creates_a_user_who_can_log_in(client, db):
    org = client.post("/api/admin/organizations", json={"name": "디지털사업부", "code": "DGT"}).json()
    u = _new(client, role="PL", display_name="홍길동", email="hong@example.com", organization_id=org["id"])
    assert (u["system_role"], u["display_name"], u["organization_name"], u["disabled"], u["projects"]) == ("PL", "홍길동", "디지털사업부", False, 0)
    c = TestClient(app, headers={"X-Requested-With": "lawa"})
    login(c, "hong", PW)
    assert c.get("/api/me/access").json()["system_role"] == "PL"
    a = db.scalar(select(AuditLog).where(AuditLog.action == "USER_CREATE"))
    assert a.actor == "tester" and PW not in str(a.detail)  # the password is never logged
    assert client.post("/api/admin/users", json={"username": "HONG", "password": PW}).status_code == 409
    assert client.post("/api/admin/users", json={"username": "x y", "password": PW}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "short", "password": "1"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "kim2", "password": PW, "email": "not-mail"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "kim3", "password": PW, "role": "ROOT"}).status_code == 422


def test_last_admin_and_self_protection(client, db):
    me = db.scalar(select(User).where(User.username == "tester"))
    r = client.patch(f"/api/admin/users/{me.id}", json={"role": "MEMBER"})
    assert r.status_code == 409 and "마지막 관리자" in r.json()["detail"]
    assert client.patch(f"/api/admin/users/{me.id}", json={"disabled": True}).status_code == 409
    second = _new(client, "admin2", role="ADMIN")
    assert client.patch(f"/api/admin/users/{me.id}", json={"disabled": True}).json()["detail"] == "자기 계정은 사용 중지할 수 없습니다."
    assert client.patch(f"/api/admin/users/{second['id']}", json={"role": "MEMBER"}).status_code == 200  # another admin remains
    db.expire_all()
    assert db.get(User, me.id).role == "ADMIN"


def test_disable_and_password_reset_sign_the_user_out(client, db):
    u = _new(client)
    c = TestClient(app, headers={"X-Requested-With": "lawa"})
    login(c, "hong", PW)
    assert c.get("/api/me/access").status_code == 200
    r = client.post(f"/api/admin/users/{u['id']}/password", json={"password": "another-pass-2"})
    assert r.status_code == 200
    assert c.get("/api/me/access").status_code == 401  # every session of that user ended
    assert db.scalar(select(UserSession).where(UserSession.user_id == u["id"])) is None
    login(c, "hong", "another-pass-2")
    assert client.patch(f"/api/admin/users/{u['id']}", json={"disabled": True}).json()["disabled"] is True
    assert c.get("/api/me/access").status_code == 401  # a disabled account's session no longer counts
    assert c.post("/api/auth/login", json={"username": "hong", "password": "another-pass-2"}).status_code in (401, 403)
    assert db.get(User, u["id"]) is not None  # switched off, not deleted
    assert client.post(f"/api/admin/users/{u['id']}/password", json={"password": "1"}).status_code == 422
    assert all(PW not in str(a.detail) and "another-pass-2" not in str(a.detail) for a in db.scalars(select(AuditLog)))


def test_organisations_tree_and_switch_off(client, db):
    top = client.post("/api/admin/organizations", json={"name": "본부", "code": "HQ"}).json()
    child = client.post("/api/admin/organizations", json={"name": "개발팀", "parent_id": top["id"]}).json()
    assert client.post("/api/admin/organizations", json={"name": "중복", "code": "HQ"}).status_code == 409
    r = client.patch(f"/api/admin/organizations/{top['id']}", json={"parent_id": child["id"]})
    assert r.status_code == 422 and "하위 조직" in r.json()["detail"]
    assert client.patch(f"/api/admin/organizations/{top['id']}", json={"parent_id": top["id"]}).status_code == 422
    assert client.patch(f"/api/admin/organizations/{child['id']}", json={"active": False}).json()["active"] is False
    assert client.post("/api/admin/users", json={"username": "lee", "password": PW, "organization_id": child["id"]}).status_code == 404
    assert len(client.get("/api/admin/organizations").json()) == 2  # nothing deleted


def test_approval_policy_api(client, db):
    r = client.get("/api/admin/approval-policy").json()
    assert r["values"] == {"pl_can_approve_requirements": True, "no_self_approval": False} and len(r["items"]) == 2
    r = client.put("/api/admin/approval-policy", json={"no_self_approval": True}).json()
    assert r["values"] == {"pl_can_approve_requirements": True, "no_self_approval": True}
    assert client.put("/api/admin/approval-policy", json={"unknown": True}).status_code == 422
    a = db.scalar(select(AuditLog).where(AuditLog.action == "APPROVAL_POLICY"))
    assert a.detail["after"]["no_self_approval"] is True and a.detail["before"]["no_self_approval"] is False


def test_backup_create_list_and_restore_preview(client, db):
    assert client.get("/api/admin/backups").json()["backups"] == []
    b = client.post("/api/admin/backups").json()
    from app.db.session import is_sqlite

    assert b["kind"] == "MANUAL" and b["size"] > 0 and b["name"].endswith(".db" if is_sqlite() else ".dump")  # SI-L: pg_dump on PostgreSQL
    path = admin.backup_dir() / b["name"]
    if is_sqlite():
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        con.close()
    client.post("/api/meetings", json={"title": "백업 이후 회의", "meeting_date": "2026-11-20"})  # one more row than the backup
    p = client.get(f"/api/admin/backups/{b['name']}/preview").json()
    row = next(t for t in p["tables"] if t["table"] == "meetings")
    assert (row["backup"], row["current"], row["difference"]) == (0, 1, -1)
    assert p["integrity"] == "ok" and p["rows_only_in_current"] >= 1 and any("사라집니다" in w for w in p["warnings"]) and len(p["steps"]) == 4
    if not is_sqlite():  # SI-L: the preview's temporary database is gone again
        from sqlalchemy import text

        from app.db.session import engine
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM pg_database WHERE datname LIKE :p"), {"p": f"{engine.url.database}_preview_%"}).scalar() == 0
    live = client.get("/api/meetings").json()
    assert len(live) == 1  # the preview changed nothing
    assert [x["name"] for x in client.get("/api/admin/backups").json()["backups"]] == [b["name"]]
    assert {a.action for a in db.scalars(select(AuditLog))} >= {"BACKUP_CREATE", "BACKUP_PREVIEW"}


def test_backup_names_cannot_leave_the_backup_folder(client):
    for bad in ("..%2Fmeeting.db", "%2E%2E%2Ftest.db", "x.txt", ".hidden.db"):
        assert client.get(f"/api/admin/backups/{bad}/preview").status_code in (404, 422), bad
    assert client.get("/api/admin/backups/missing.db/preview").status_code == 404
    admin.backup_dir().mkdir(parents=True, exist_ok=True)
    (admin.backup_dir() / "broken.db").write_bytes(b"not a database at all" * 10)
    r = client.get("/api/admin/backups/broken.db/preview")
    assert r.status_code == 422
    outside = admin.backup_dir().parent / "outside.db"  # a link inside the folder that points out of it is not followed
    sqlite3.connect(outside).close()
    (admin.backup_dir() / "link.db").symlink_to(outside)
    assert client.get("/api/admin/backups/link.db/preview").status_code == 404
    assert "link.db" not in {b["name"] for b in client.get("/api/admin/backups").json()["backups"]}
    outside.unlink()


def test_admin_api_refuses_others(client, db):
    c = user_client(db, "pm", role="PM")
    for method, path in (("GET", "/api/admin/users"), ("POST", "/api/admin/backups"), ("PUT", "/api/admin/approval-policy")):
        assert c.request(method, path, json={}).status_code == 403
    assert admin.list_backups() == []
