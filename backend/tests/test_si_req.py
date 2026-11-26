"""SI-E: requirements — numbering, states, approval and versions, permissions, project delete guard."""

from datetime import date

import pytest
from sqlalchemy import select

from app.models import ApprovalRequest, EntityHistory, Project, Requirement, RequirementVersion
from tests.test_continuity_rules import meeting
from tests.test_si_access import uid, user_client


@pytest.fixture
def pid(client):
    return client.post("/api/projects", json={"name": "요구 프로젝트", "project_code": "REQP"}).json()["id"]


def new(client, pid, title="계약 조회 화면", **kw):
    r = client.post(f"/api/projects/{pid}/requirements", json={"title": title} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def move(client, rid, to, note=None):
    return client.post(f"/api/requirements/{rid}/transition", json={"to": to, "note": note})


def approve_flow(client, approver, rid):
    """REVIEW → approval request → approved by `approver`."""
    a = client.post(f"/api/requirements/{rid}/request-approval")
    assert a.status_code == 201, a.text
    r = approver.post(f"/api/approvals/{a.json()['approval_id']}/approve")
    assert r.status_code == 200, r.text
    return a.json()["approval_id"]


@pytest.fixture
def team(client, db, pid):
    out = {}
    for name, role in (("pl", "PL"), ("kim", "MEMBER")):
        out[name] = user_client(db, name)
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, name), "project_role": role})
    return out


def test_numbers_are_per_project_and_never_reused(client, db, pid):
    a, b = new(client, pid), new(client, pid, "배치 결과 조회")
    assert (a["req_code"], b["req_code"], a["status"], a["current_version"]) == ("REQ-001", "REQ-002", "DRAFT", 1)
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    assert new(client, other)["req_code"] == "REQ-001"
    assert client.delete(f"/api/requirements/{b['id']}").status_code == 204
    assert new(client, pid, "세 번째")["req_code"] == "REQ-003"  # REQ-002 is not reused
    assert [r["req_code"] for r in client.get(f"/api/projects/{pid}/requirements").json()] == ["REQ-001", "REQ-003"]
    assert client.get(f"/api/requirements/{b['id']}").status_code == 404


def test_validation(client, db, pid):
    assert client.post(f"/api/projects/{pid}/requirements", json={"title": "  "}).status_code == 422
    assert client.post(f"/api/projects/{pid}/requirements", json={"title": "x", "category": "UI"}).status_code == 422
    assert client.post(f"/api/projects/{pid}/requirements", json={"title": "x", "owner_user_id": "0" * 32}).status_code == 422
    r = new(client, pid, "  검색 ", description=" 내용 ", category="INTERFACE", priority="HIGH", owner_name=" 고객 담당 ")
    assert (r["title"], r["description"], r["category_label"], r["owner"]) == ("검색", "내용", "인터페이스", "고객 담당")


def test_state_machine(client, db, pid, team):
    rid = new(client, pid)["id"]
    assert move(client, rid, "APPROVED").status_code == 422  # only through an approval request
    assert move(client, rid, "IMPLEMENTED").status_code == 409
    assert move(client, rid, "DEFERRED").status_code == 422  # needs a reason
    assert move(client, rid, "REVIEW").status_code == 200
    assert move(team["kim"], rid, "REJECTED", "범위 밖").status_code == 403
    assert move(team["pl"], rid, "REJECTED").status_code == 422
    assert move(team["pl"], rid, "REJECTED", "계약 범위 밖").json()["status"] == "REJECTED"  # PL may reject (user decision)
    assert move(client, rid, "DRAFT").status_code == 200
    detail = client.get(f"/api/requirements/{rid}").json()
    assert {m["to"] for m in detail["transitions"]} == {"REVIEW", "DEFERRED"}
    h = db.scalars(select(EntityHistory).where(EntityHistory.target_id == rid, EntityHistory.field == "status")).all()
    assert any(x.new_value == "REJECTED" and x.evidence == "계약 범위 밖" and x.changed_by == "pl" for x in h)


def test_approval_versions_and_reopening(client, db, pid, team):
    rid = new(client, pid, description="계약 목록을 조회한다")["id"]
    assert client.post(f"/api/requirements/{rid}/request-approval").status_code == 409  # still a draft
    move(client, rid, "REVIEW")
    a = client.post(f"/api/requirements/{rid}/request-approval").json()["approval_id"]
    assert client.post(f"/api/requirements/{rid}/request-approval").status_code == 409
    assert team["kim"].post(f"/api/approvals/{a}/approve").status_code == 403
    assert team["pl"].post(f"/api/approvals/{a}/approve").status_code == 200
    d = client.get(f"/api/requirements/{rid}").json()
    assert d["status"] == "APPROVED" and [(v["version"], v["approved_by"]) for v in d["versions"]] == [(1, "pl")]
    assert d["versions"][0]["snapshot"]["description"] == "계약 목록을 조회한다"
    # approved content cannot change silently
    assert client.patch(f"/api/requirements/{rid}", json={"description": "계약·청약 목록을 조회한다"}).status_code == 422
    r = client.patch(f"/api/requirements/{rid}", json={"description": "계약·청약 목록을 조회한다", "change_reason": "고객 요청 (11/26 회의)"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["current_version"]) == ("REVIEW", 2)
    d = client.get(f"/api/requirements/{rid}").json()
    assert d["diff_from_approved"] == [{"field": "description", "approved": "계약 목록을 조회한다", "current": "계약·청약 목록을 조회한다"}]
    assert len(d["versions"]) == 1  # v2 is not approved yet
    assert client.patch(f"/api/requirements/{rid}", json={"owner_name": "고객 박과장"}).json()["current_version"] == 2  # owner: no new version
    approve_flow(client, client, rid)
    vs = client.get(f"/api/requirements/{rid}").json()["versions"]
    assert [(v["version"], v["change_reason"]) for v in vs] == [(2, "고객 요청 (11/26 회의)"), (1, None)]
    assert vs[1]["snapshot"]["description"] == "계약 목록을 조회한다"  # v1 kept as it was


def test_stale_approval_and_edits_refused(client, db, pid):
    rid = new(client, pid)["id"]
    move(client, rid, "REVIEW")
    a = client.post(f"/api/requirements/{rid}/request-approval").json()["approval_id"]
    client.patch(f"/api/requirements/{rid}", json={"title": "바뀐 제목"})
    assert client.post(f"/api/approvals/{a}/approve").status_code == 409
    db.expire_all()
    assert db.get(ApprovalRequest, a).status == "STALE" and db.get(Requirement, rid).status == "REVIEW"
    a2 = client.post(f"/api/requirements/{rid}/request-approval").json()["approval_id"]
    assert client.post(f"/api/approvals/{a2}/approve", json={"edits": {"title": "x"}}).status_code == 422
    assert client.post(f"/api/approvals/{a2}/reject", json={"note": "범위 재확인"}).status_code == 200
    db.expire_all()
    assert db.get(Requirement, rid).status == "REVIEW"  # a rejected request leaves it in review


def test_implementation_verification_and_rollback(client, db, pid, team):
    rid = new(client, pid)["id"]
    move(client, rid, "REVIEW")
    approve_flow(client, client, rid)
    r = client.patch(f"/api/requirements/{rid}", json={"owner_user_id": uid(db, "kim")})  # owner of an approved one: no reason, no new version
    assert r.status_code == 200 and (r.json()["status"], r.json()["current_version"], r.json()["owner"]) == ("APPROVED", 1, "kim")
    assert move(team["pl"], rid, "IN_PROGRESS").status_code == 200
    assert move(team["pl"], rid, "IMPLEMENTED").status_code == 200
    assert move(team["pl"], rid, "VERIFIED").status_code == 422  # needs its basis until test results exist
    assert move(team["pl"], rid, "VERIFIED", "UAT 시나리오 3건 통과(고객 확인)").status_code == 200
    assert move(team["pl"], rid, "IN_PROGRESS", "결함 발견").status_code == 403  # rollback: PM only
    assert move(client, rid, "IN_PROGRESS", "결함 발견").json()["status"] == "IN_PROGRESS"
    assert client.delete(f"/api/requirements/{rid}").status_code == 409  # only drafts / rejected


def test_permissions_and_visibility(client, db, pid, team):
    assert team["kim"].post(f"/api/projects/{pid}/requirements", json={"title": "x"}).status_code == 403
    assert team["pl"].post(f"/api/projects/{pid}/requirements", json={"title": "PL 작성"}).status_code == 201
    rid = new(client, pid)["id"]
    assert team["kim"].patch(f"/api/requirements/{rid}", json={"title": "x"}).status_code == 403
    assert team["kim"].get(f"/api/requirements/{rid}").json()["can"] == {"edit": False, "approve": False, "request_approval": False, "delete": False}
    out = user_client(db, "out")
    assert out.get(f"/api/requirements/{rid}").status_code == 404 and out.get("/api/requirements").json() == []
    assert len(team["kim"].get("/api/requirements").json()) == 2


def test_requirement_links_and_picker(client, db, pid):
    m, _ = meeting(db, db.get(Project, pid), date(2026, 11, 20), "요구 회의", tasks=[])
    db.commit()
    r = new(client, pid, source="MEETING", source_ref={"meeting_id": m.id, "timestamp": "00:12:30"})
    link = client.post(f"/api/projects/{pid}/links", json={"source_type": "REQUIREMENT", "source_id": r["id"], "relation_type": "DERIVED_FROM",
                                                            "target_type": "MEETING", "target_id": m.id})
    assert link.status_code == 201
    d = client.get(f"/api/requirements/{r['id']}").json()
    assert d["source_ref"]["timestamp"] == "00:12:30" and [x["other"]["label"] for x in d["links"]["links"]] == ["요구 회의"]
    objs = client.get(f"/api/projects/{pid}/trace/objects", params={"type": "REQUIREMENT"}).json()
    assert [o["label"] for o in objs] == ["REQ-001 계약 조회 화면"]
    assert client.get(f"/api/projects/{pid}/trace/objects", params={"type": "DELIVERABLE"}).status_code == 422


def test_project_with_requirements_cannot_be_deleted(client, db, pid):
    rid = new(client, pid)["id"]
    client.delete(f"/api/requirements/{rid}")  # even a deleted one keeps the project
    prev = client.get(f"/api/projects/{pid}/delete-preview").json()
    assert "요구사항 1건" in prev["blocked_reason"]
    r = client.delete(f"/api/projects/{pid}", params={"confirm_code": "REQP"})
    assert r.status_code == 409 and "보관" in r.json()["detail"]
    db.expire_all()
    assert db.get(Project, pid) is not None and db.scalar(select(RequirementVersion)) is None
    empty = client.post("/api/projects", json={"name": "빈", "project_code": "EMP"}).json()["id"]
    assert client.get(f"/api/projects/{empty}/delete-preview").json()["blocked_reason"] is None
