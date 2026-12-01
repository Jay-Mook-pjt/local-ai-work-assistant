"""SI-C: roles, project membership as the visibility boundary, project-level permissions."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import access, auth
from app.main import app
from app.models import AuditLog, Project, ProjectMember, User
from tests.conftest import login


def user_client(db, username: str, role: str | None = None) -> TestClient:
    auth.create_user(db, username, f"{username}-password-1", role=role)
    c = TestClient(app, headers={"X-Requested-With": "lawa"})
    login(c, username, f"{username}-password-1")
    return c


def uid(db, username: str) -> str:
    return db.scalar(select(User.id).where(User.username == username))


@pytest.fixture
def proj(client):
    r = client.post("/api/projects", json={"name": "권한 프로젝트", "project_code": "ACL"})
    assert r.status_code == 201, r.text
    return r.json()


def test_first_user_is_admin_and_later_ones_members(client, db):
    assert db.scalar(select(User.role).where(User.username == "tester")) == "ADMIN"
    user_client(db, "kim")
    assert db.scalar(select(User.role).where(User.username == "kim")) == "MEMBER"
    with pytest.raises(auth.AuthError):
        auth.create_user(db, "lee", "lee-password-1", role="ROOT")


def test_creator_becomes_pm(client, db, proj):
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == proj["id"]))
    assert (m.user_id, m.project_role, m.left_at) == (uid(db, "tester"), "PM", None)


def test_non_member_sees_nothing_of_the_project(client, db, proj):
    c = user_client(db, "outsider")
    assert c.get("/api/projects").json() == []
    for path in ("", "/meetings", "/risks", "/intelligence", "/members", "/phases", "/links"):
        r = c.get(f"/api/projects/{proj['id']}{path}")
        assert r.status_code == 404, (path, r.status_code)
        assert r.json()["detail"] == "프로젝트를 찾을 수 없습니다."  # same answer as a missing project
    assert c.get("/api/portfolio").json()["projects"] == []
    denied = db.scalars(select(AuditLog).where(AuditLog.action == "ACCESS_DENIED")).all()
    assert denied and all(a.actor == "outsider" and a.project_id == proj["id"] for a in denied)


def test_every_project_route_is_guarded_for_non_members(client, db, proj):
    """Every route with {project_id} in its path, every method: a non-member gets 404 before anything runs."""
    c = user_client(db, "outsider")
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if "{project_id}" not in path:
            continue
        url = path.replace("{project_id}", proj["id"])
        for k in ("member_id", "phase_id", "obj_id", "briefing_id", "signal_id", "report_id"):
            url = url.replace("{" + k + "}", "0" * 32)
        url = url.replace("{obj_type}", "MEETING")
        for method in methods:
            r = c.request(method.upper(), url, json={})
            assert r.status_code == 404, (method, path, r.status_code, r.text[:120])
            checked += 1
    assert checked > 30
    # every one of them was refused by the guard (audited), not by the route's own 'not found'
    n = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "ACCESS_DENIED", AuditLog.actor == "outsider"))
    assert n == checked


def test_member_role_can_view_but_not_manage(client, db, proj):
    c = user_client(db, "kim")
    client.post(f"/api/projects/{proj['id']}/members", json={"user_id": uid(db, "kim"), "project_role": "MEMBER"})
    assert c.get(f"/api/projects/{proj['id']}").status_code == 200
    assert [p["id"] for p in c.get("/api/projects").json()] == [proj["id"]]
    body = {"name": "바꿈", "project_code": "ACL"}
    assert c.put(f"/api/projects/{proj['id']}", json=body).status_code == 403
    assert c.post(f"/api/projects/{proj['id']}/members", json={"user_id": uid(db, "kim"), "project_role": "PM"}).status_code == 403
    assert c.post(f"/api/projects/{proj['id']}/phases/template").status_code == 403
    assert c.post(f"/api/projects/{proj['id']}/close", json={}).status_code == 403
    assert c.get(f"/api/projects/{proj['id']}/delete-preview").status_code == 403
    assert c.delete(f"/api/projects/{proj['id']}", params={"confirm_code": "ACL"}).status_code == 403
    assert db.get(Project, proj["id"]).name == "권한 프로젝트"
    acc = c.get("/api/me/access", params={"project_id": proj["id"]}).json()
    assert acc["system_role"] == "MEMBER" and acc["project_role"] == "MEMBER" and acc["permissions"] == [
        "project.view", "link.create", "wbs.progress", "cr.create", "deliv.upload", "test.record",
        "meeting.create", "meeting.edit", "doc.upload", "mail.send", "briefing.create",  # SI-K additions
        "ai.context", "worklog.write", "myreport.create"]  # role-based workspace PHASE 1


def test_project_pm_without_system_admin_can_manage(client, db, proj):
    c = user_client(db, "park")
    client.post(f"/api/projects/{proj['id']}/members", json={"user_id": uid(db, "park"), "project_role": "PM"})
    r = c.put(f"/api/projects/{proj['id']}", json={"name": "PM이 바꿈", "project_code": "ACL"})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/projects/{proj['id']}/phases/template").status_code == 201
    assert c.get("/api/me/access", params={"project_id": proj["id"]}).json()["permissions"] == list(access.PERMISSIONS)


def test_left_member_loses_access(client, db, proj):
    c = user_client(db, "kim")
    m = client.post(f"/api/projects/{proj['id']}/members", json={"user_id": uid(db, "kim"), "project_role": "PL"}).json()
    assert c.get(f"/api/projects/{proj['id']}").status_code == 200
    assert client.delete(f"/api/projects/{proj['id']}/members/{m['id']}").status_code == 200
    assert c.get(f"/api/projects/{proj['id']}").status_code == 404
    assert c.get("/api/projects").json() == [] and c.get("/api/portfolio").json()["projects"] == []


def test_project_creation_needs_admin_or_pm(client, db):
    member = user_client(db, "kim")
    assert member.post("/api/projects", json={"name": "x", "project_code": "X1"}).status_code == 403
    pm = user_client(db, "park", role="PM")
    r = pm.post("/api/projects", json={"name": "PM 프로젝트", "project_code": "X2"})
    assert r.status_code == 201
    assert [p["project_code"] for p in pm.get("/api/projects").json()] == ["X2"]  # only their own project
    assert {p["project_code"] for p in client.get("/api/projects").json()} == {"X2"}  # ADMIN sees all


def test_permission_typo_fails_loudly(db):
    with pytest.raises(KeyError):
        access.can(db, None, "project.veiw", "0" * 32)
    assert access.can(db, None, "project.view", "0" * 32) is False
