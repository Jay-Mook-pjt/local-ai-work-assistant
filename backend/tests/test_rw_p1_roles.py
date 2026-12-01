"""Role-based workspace PHASE 1: the DEVELOPER project role, five new permissions, the AI scope (ai.context) and the
workspace information in /api/me/access (docs/role-workspace/PHASE0-analysis.md §6, user decisions D1·D3 2026-12-01)."""

from __future__ import annotations

import pytest

from app.core import access
from app.models import User
from tests.test_si_access import uid, user_client

ALL = {"PM", "PL", "DEVELOPER", "MEMBER", "TESTER"}
PM_PL = {"PM", "PL"}
PM = {"PM"}
TEST = {"PM", "PL", "TESTER"}

# The whole table, written out: any change to who may do what must change this test too.
EXPECTED: dict[str, set[str]] = {
    **dict.fromkeys(("project.view", "link.create", "wbs.progress", "cr.create", "deliv.upload", "test.record", "meeting.create", "meeting.edit",
                     "doc.upload", "mail.send", "briefing.create"), ALL),
    **dict.fromkeys(("test.manage", "defect.manage"), TEST),
    **dict.fromkeys(("project.edit", "project.members", "project.close", "project.delete", "wbs.baseline", "req.rollback", "cr.approve",
                     "deliv.approve", "report.finalize"), PM),
    **dict.fromkeys(("link.delete", "link.decide", "wbs.edit", "req.edit", "req.approve", "cr.edit", "cr.impact", "deliv.edit", "report.template",
                     "meeting.delete", "memory.decide", "task.edit", "doc.delete", "report.create", "contact.manage", "intel.manage", "workflow.run"),
                    PM_PL),
    # PHASE 1
    "ai.context": ALL,
    "techenv.edit": PM_PL,
    "knowledge.verify": PM_PL,
    "worklog.write": ALL,
    "myreport.create": ALL,
}


def test_permission_table_is_exactly_as_decided():
    assert set(access.PROJECT_ROLES) == ALL
    assert {p: set(r) for p, r in access.PERMISSIONS.items()} == EXPECTED
    assert set(access.PERMISSION_LABEL) == set(access.PERMISSIONS)  # every permission has a Korean label
    assert len(EXPECTED) == 44


def test_developer_starts_with_exactly_the_member_rights():
    for perm, roles in access.PERMISSIONS.items():
        assert ("DEVELOPER" in roles) == ("MEMBER" in roles), perm


@pytest.fixture
def two(client, db):
    """Project A: kim DEVELOPER, lee TESTER. Project B: kim PL. Project C: nobody but the admin."""
    ids = {k: client.post("/api/projects", json={"name": f"{k} 프로젝트", "project_code": f"RW{k}"}).json()["id"] for k in "ABC"}
    cs = {n: user_client(db, n) for n in ("kim", "lee", "out")}
    for p, n, role in (("A", "kim", "DEVELOPER"), ("A", "lee", "TESTER"), ("B", "kim", "PL")):
        r = client.post(f"/api/projects/{ids[p]}/members", json={"user_id": uid(db, n), "project_role": role})
        assert r.status_code == 201, r.text
    return {**ids, **cs}


@pytest.mark.parametrize(("project", "user", "allowed"), [("A", "kim", "ALL"), ("B", "kim", "PM_PL"), ("C", "kim", "NONE"), ("A", "lee", "TEST")])
def test_permissions_follow_the_role_in_each_project(client, db, two, project, user, allowed):
    """Same user, different project, different rights; a project the user is not in grants nothing."""
    u = db.get(User, uid(db, user))
    role = {"ALL": "DEVELOPER", "PM_PL": "PL", "TEST": "TESTER", "NONE": None}[allowed]
    got = set(access.permissions(db, u, two[project]))
    assert got == {p for p, r in EXPECTED.items() if role in r}


def test_project_role_values_are_checked(client, db, two):
    n = user_client(db, "park")  # noqa: F841 - creates the account
    r = client.post(f"/api/projects/{two['A']}/members", json={"user_id": uid(db, "park"), "project_role": "ARCHITECT"})
    assert r.status_code == 422
    r = client.post(f"/api/projects/{two['C']}/members", json={"user_id": uid(db, "park"), "project_role": "DEVELOPER"})
    assert r.status_code == 201 and r.json()["project_role"] == "DEVELOPER"
    names = {m["username"]: m for m in client.get(f"/api/projects/{two['A']}/members").json()}
    assert names["kim"]["project_role"] == "DEVELOPER"


def test_developer_is_refused_pm_pl_work_by_the_api(client, db, two):
    """Menus are a convenience; the API itself refuses (403 in a visible project, 404 in another)."""
    kim, pid = two["kim"], two["A"]
    assert kim.post(f"/api/projects/{pid}/requirements", json={"title": "개발자가 만든 요구사항"}).status_code == 403  # req.edit
    assert kim.post(f"/api/projects/{pid}/wbs", json={"title": "개발자가 만든 WBS"}).status_code == 403  # wbs.edit
    assert kim.post(f"/api/projects/{two['C']}/requirements", json={"title": "x"}).status_code == 404  # not a member
    assert kim.post(f"/api/projects/{pid}/change-requests", json={"title": "개발자 변경 요청", "description": "사유"}).status_code == 201  # cr.create


def test_ai_scope_is_visible_projects_with_ai_context(client, db, two, monkeypatch):
    kim = db.get(User, uid(db, "kim"))
    assert access.ai_project_ids(db, kim) == access.visible_project_ids(db, kim) == {two["A"], two["B"]}
    assert access.ai_project_ids(db, db.get(User, uid(db, "out"))) == set()
    assert access.ai_project_ids(db, db.scalar(__import__("sqlalchemy").select(User).where(User.role == "ADMIN"))) is None
    # taking ai.context away from developers removes project A from the AI's reach, but not from what kim sees
    monkeypatch.setitem(access.PERMISSIONS, "ai.context", frozenset(ALL - {"DEVELOPER"}))
    assert access.ai_project_ids(db, kim) == {two["B"]}
    assert access.visible_project_ids(db, kim) == {two["A"], two["B"]}


def test_chat_answer_uses_the_ai_scope(client, db, two, monkeypatch):
    """The assistant reads ai_project_ids at answer time (not just the visible projects)."""
    from app.db.session import SessionLocal
    from app.services.chat import store

    seen = {}

    def fake_answer(db_, question, **kw):
        seen["allowed"] = kw["allowed"]
        raise RuntimeError("stop here")  # the store turns this into a FAILED answer; only the scope matters here

    monkeypatch.setitem(access.PERMISSIONS, "ai.context", frozenset(ALL - {"DEVELOPER"}))
    monkeypatch.setattr(store.orch, "answer", fake_answer)
    s = store.create_session(db, uid(db, "kim"), None, None)
    _, answer = store.ask(db, s, "이번 주 업무 알려줘")
    store.run(SessionLocal, answer.id)
    assert seen["allowed"] == {two["B"]}


def test_me_access_lists_projects_roles_and_workspace(client, db, two):
    a = two["kim"].get("/api/me/access").json()
    assert {(p["project_code"], p["project_role"], p["workspace"], p["role_label"]) for p in a["projects"]} == {
        ("RWA", "DEVELOPER", "DEV", "개발자"), ("RWB", "PL", "PL", "PL")}
    assert a["workspace"] == "PL"  # one DEV, one PL → tie → PL comes first
    one = two["kim"].get("/api/me/access", params={"project_id": two["A"]}).json()
    assert one["project_role"] == "DEVELOPER" and one["project_workspace"] == "DEV" and "worklog.write" in one["permissions"]
    assert "techenv.edit" not in one["permissions"]
    assert two["kim"].get("/api/me/access", params={"project_id": two["C"]}).status_code == 404
    assert two["lee"].get("/api/me/access").json()["workspace"] == "QA"
    out = two["out"].get("/api/me/access").json()
    assert out["projects"] == [] and out["workspace"] == "MEMBER"
    admin = client.get("/api/me/access").json()
    assert admin["workspace"] == "PM"


def test_primary_workspace_rules():
    pw = access.primary_workspace
    pm_user, member = User(username="a", role="PM"), User(username="b")
    assert pw(member, ["DEVELOPER", "DEVELOPER", "PL"]) == "DEV"  # the most frequent role wins
    assert pw(member, ["TESTER", "DEVELOPER"]) == "QA"  # tie → PM, PL, QA, DEV, MEMBER
    assert pw(member, ["MEMBER"]) == "MEMBER"
    assert pw(pm_user, []) == "PM" and pw(member, []) == "MEMBER" and pw(User(username="c", role="PL"), []) == "PL"
