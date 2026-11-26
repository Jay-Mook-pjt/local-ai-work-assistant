"""SI-C: project members, phases, closing, scope and their change history; migration 0004."""

import importlib.util

from sqlalchemy import create_engine, select

from app.db import migrate
from app.models import EntityHistory, ProjectMember
from tests.test_si_access import proj, uid, user_client  # noqa: F401


def hist(db, pid, field=None):
    q = select(EntityHistory).where(EntityHistory.project_id == pid)
    if field:
        q = q.where(EntityHistory.field == field)
    return list(db.scalars(q.order_by(EntityHistory.at)))


def test_members_add_update_remove_rejoin(client, db, proj):  # noqa: F811
    pid = proj["id"]
    user_client(db, "kim")
    kim = uid(db, "kim")
    m = client.post(f"/api/projects/{pid}/members", json={"user_id": kim, "project_role": "PL", "responsibility": "  개발 총괄 "})
    assert m.status_code == 201 and m.json()["responsibility"] == "개발 총괄"
    mid = m.json()["id"]
    assert client.post(f"/api/projects/{pid}/members", json={"user_id": kim, "project_role": "MEMBER"}).status_code == 409
    assert client.post(f"/api/projects/{pid}/members", json={"user_id": "0" * 32, "project_role": "MEMBER"}).status_code == 404
    assert client.post(f"/api/projects/{pid}/members", json={"user_id": kim, "project_role": "OWNER"}).status_code == 422
    r = client.patch(f"/api/projects/{pid}/members/{mid}", json={"project_role": "MEMBER"})
    assert r.status_code == 200 and r.json()["project_role"] == "MEMBER"
    assert [x["username"] for x in client.get(f"/api/projects/{pid}/members").json()] == ["tester", "kim"]  # PM first
    assert client.delete(f"/api/projects/{pid}/members/{mid}").json()["active"] is False
    assert [x["username"] for x in client.get(f"/api/projects/{pid}/members").json()] == ["tester"]
    assert len(client.get(f"/api/projects/{pid}/members", params={"include_left": True}).json()) == 2
    again = client.post(f"/api/projects/{pid}/members", json={"user_id": kim, "project_role": "TESTER"})
    assert again.status_code == 201 and again.json()["id"] == mid  # same row, history kept
    roles = [(h.old_value, h.new_value) for h in hist(db, pid, "project_role") if h.target_id == mid]
    assert roles == [(None, "PL"), ("PL", "MEMBER"), ("MEMBER", "TESTER")]
    assert [h.field for h in hist(db, pid, "left_at") if h.target_id == mid] == ["left_at", "left_at"]


def test_last_pm_is_protected(client, db, proj):  # noqa: F811
    pid = proj["id"]
    me = db.scalar(select(ProjectMember).where(ProjectMember.project_id == pid))
    assert client.patch(f"/api/projects/{pid}/members/{me.id}", json={"project_role": "PL"}).status_code == 409
    assert client.delete(f"/api/projects/{pid}/members/{me.id}").status_code == 409
    user_client(db, "park")
    client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, "park"), "project_role": "PM"})
    assert client.patch(f"/api/projects/{pid}/members/{me.id}", json={"project_role": "PL"}).status_code == 200


def test_phases_template_crud_and_current(client, db, proj):  # noqa: F811
    pid = proj["id"]
    r = client.post(f"/api/projects/{pid}/phases/template")
    assert r.status_code == 201 and [p["name"] for p in r.json()["phases"]] == ["착수", "분석", "설계", "개발", "테스트", "이행", "종료"]
    assert client.post(f"/api/projects/{pid}/phases/template").status_code == 409
    body = client.get(f"/api/projects/{pid}/phases").json()
    assert body["current_phase_id"] is None
    ana = body["phases"][1]
    r = client.patch(f"/api/projects/{pid}/phases/{ana['id']}", json={"status": "IN_PROGRESS", "planned_start": "2026-12-01", "planned_end": "2026-12-31"})
    assert r.status_code == 200
    assert client.get(f"/api/projects/{pid}/phases").json()["current_phase_id"] == ana["id"]
    bad = client.patch(f"/api/projects/{pid}/phases/{ana['id']}", json={"planned_end": "2026-11-01"})  # before the stored start
    assert bad.status_code == 422
    assert client.patch(f"/api/projects/{pid}/phases/{ana['id']}", json={"name": "   "}).status_code == 422
    new = client.post(f"/api/projects/{pid}/phases", json={"name": "안정화"})
    assert new.status_code == 201 and new.json()["seq"] == 8
    assert client.delete(f"/api/projects/{pid}/phases/{new.json()['id']}").status_code == 204
    assert len(client.get(f"/api/projects/{pid}/phases").json()["phases"]) == 7
    assert client.patch(f"/api/projects/{pid}/phases/{new.json()['id']}", json={"name": "x"}).status_code == 404
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()
    assert client.patch(f"/api/projects/{other['id']}/phases/{ana['id']}", json={"name": "x"}).status_code == 404  # not that project's phase
    assert any(h.field == "status" and h.new_value == "IN_PROGRESS" for h in hist(db, pid))


def test_close_and_reopen(client, db, proj):  # noqa: F811
    pid = proj["id"]
    r = client.post(f"/api/projects/{pid}/close", json={"note": " 검수 완료 "})
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED" and r.json()["closed_at"] and r.json()["closing_note"] == "검수 완료"
    assert client.post(f"/api/projects/{pid}/close", json={}).status_code == 409
    out = client.get(f"/api/projects/{pid}").json()
    assert out["closed_at"] and out["closing_note"] == "검수 완료"
    r = client.post(f"/api/projects/{pid}/reopen")
    assert r.json()["status"] == "IN_PROGRESS" and r.json()["closed_at"] is None and r.json()["closing_note"] == "검수 완료"
    assert client.post(f"/api/projects/{pid}/reopen").status_code == 409
    statuses = [(h.old_value, h.new_value) for h in hist(db, pid, "status")]
    assert statuses == [("PLANNED", "COMPLETED"), ("COMPLETED", "IN_PROGRESS")]
    assert len(client.get(f"/api/projects/{pid}/org-history").json()) >= 4


def test_scope_is_kept_when_a_client_does_not_send_it(client, db, proj):  # noqa: F811
    pid = proj["id"]
    base = {"name": "권한 프로젝트", "project_code": "ACL"}
    assert client.put(f"/api/projects/{pid}", json=base | {"scope": "  대출 심사 화면 20본 "}).json()["scope"] == "대출 심사 화면 20본"
    assert client.put(f"/api/projects/{pid}", json=base | {"description": "설명"}).json()["scope"] == "대출 심사 화면 20본"  # older screens
    assert client.put(f"/api/projects/{pid}", json=base | {"scope": ""}).json()["scope"] is None


def _load_0004():
    path = migrate.MIGRATIONS_DIR / "0004_project_access.py"
    spec = importlib.util.spec_from_file_location("m0004", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_0004_fills_only_empty_roles_and_adds_pm_once(tmp_path):
    from app.db.session import Base

    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        conn.exec_driver_sql("INSERT INTO users (id, username, password_hash, created_at, disabled, role) VALUES ('a'||hex(randomblob(15)), 'old', 'x', '2026-01-01', 0, NULL)")
        conn.exec_driver_sql("INSERT INTO users (id, username, password_hash, created_at, disabled, role) VALUES ('b'||hex(randomblob(15)), 'pm', 'x', '2026-01-01', 0, 'PM')")
        conn.exec_driver_sql("INSERT INTO projects (id, project_code, name, description, customer_name, manager, status, keywords, created_at, updated_at) "
                             "VALUES ('c'||hex(randomblob(15)), 'P1', 'p', '', '', '', 'PLANNED', '[]', '2026-01-01', '2026-01-01')")
    mod = _load_0004()
    for _ in range(2):  # idempotent
        with eng.begin() as conn:
            mod.upgrade(conn)
    with eng.connect() as conn:
        assert dict(conn.exec_driver_sql("SELECT username, role FROM users").fetchall()) == {"old": "ADMIN", "pm": "PM"}  # an existing value is never overwritten
        assert conn.exec_driver_sql("SELECT count(*), min(project_role) FROM project_members").fetchone() == (2, "PM")


def test_migration_0004_skips_a_database_without_the_tables(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'e.db'}")
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id TEXT)")
        _load_0004().upgrade(conn)  # no project_members table → nothing to do, no error

