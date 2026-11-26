"""PHASE C: approval requests (generic) and the audit log."""

import pytest
from sqlalchemy import select

from app.core import approvals
from app.models import ApprovalRequest, AuditLog, Project
from tests.conftest import make_meeting


@pytest.fixture
def rename_kind():
    """A test approval kind: rename a project. Fingerprint = current name (stale if renamed meanwhile)."""

    def apply(db, req, edits):
        p = db.get(Project, req.target_id)
        p.name = (edits or {}).get("name") or req.proposed["name"]

    approvals.register("TEST_RENAME", approvals.Handler(apply=apply, fingerprint=lambda db, req: db.get(Project, req.target_id).name))
    yield "TEST_RENAME"
    approvals.HANDLERS.pop("TEST_RENAME", None)


def _project(db, name="원래 이름"):
    p = Project(project_code="P1", name=name)
    db.add(p)
    db.commit()
    return p


def test_nothing_changes_until_approved(client, db, rename_kind):
    p = _project(db)
    req = approvals.create(db, rename_kind, title="이름 변경", proposed={"name": "새 이름"}, project_id=p.id, target_type="project", target_id=p.id,
                           evidence={"quote": "이름을 바꾸기로 했습니다"})
    db.expire_all()
    assert db.get(Project, p.id).name == "원래 이름"
    listed = client.get("/api/approvals", params={"status": "PENDING"}).json()
    assert [x["id"] for x in listed] == [req.id] and listed[0]["evidence"]["quote"]
    r = client.post(f"/api/approvals/{req.id}/approve", json={"edits": {"name": "사용자가 고친 이름"}, "note": "확인함"})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED" and r.json()["decided_by"] == "tester"
    db.expire_all()
    assert db.get(Project, p.id).name == "사용자가 고친 이름"
    assert client.post(f"/api/approvals/{req.id}/approve").status_code == 409  # only once


def test_reject_leaves_target_alone(client, db, rename_kind):
    p = _project(db)
    req = approvals.create(db, rename_kind, title="이름 변경", proposed={"name": "새 이름"}, target_type="project", target_id=p.id)
    assert client.post(f"/api/approvals/{req.id}/reject", json={"note": "아님"}).json()["status"] == "REJECTED"
    db.expire_all()
    assert db.get(Project, p.id).name == "원래 이름"


def test_stale_request_is_refused(client, db, rename_kind):
    p = _project(db)
    req = approvals.create(db, rename_kind, title="이름 변경", proposed={"name": "새 이름"}, target_type="project", target_id=p.id)
    db.get(Project, p.id).name = "그 사이 바뀐 이름"
    db.commit()
    r = client.post(f"/api/approvals/{req.id}/approve")
    assert r.status_code == 409 and "대상이 바뀌어" in r.json()["detail"]
    db.expire_all()
    assert db.get(Project, p.id).name == "그 사이 바뀐 이름" and db.get(ApprovalRequest, req.id).status == "STALE"


def test_unknown_kind_and_ids(client, db):
    with pytest.raises(approvals.ApprovalError):
        approvals.create(db, "NOPE", title="x", proposed={})
    assert client.post(f"/api/approvals/{'0' * 32}/approve").status_code == 404
    assert client.post("/api/approvals/xyz/approve").status_code == 422


def test_consequential_actions_are_audited(client, db):
    m = make_meeting(client)
    client.put(f"/api/meetings/{m['id']}/minutes", json={"meeting_summary": "요약", "action_items": [{"task": "업무"}]})
    item = client.get(f"/api/meetings/{m['id']}/minutes").json()["action_items"][0]
    client.patch(f"/api/meetings/{m['id']}/action-items/{item['id']}", json={"status": "IN_PROGRESS"})
    client.delete(f"/api/meetings/{m['id']}")
    rows = client.get("/api/audit-logs").json()
    acts = [(r["action"], r["target_type"], r["actor"]) for r in rows]
    assert ("MINUTES_EDIT", "meeting", "tester") in acts and ("STATUS_CHANGE", "action_item", "tester") in acts and ("DELETE", "meeting", "tester") in acts
    deleted = next(r for r in rows if r["action"] == "DELETE")
    assert deleted["detail"]["title"] == "테스트 회의"  # what was deleted stays known
    assert client.get("/api/audit-logs", params={"action": "DELETE"}).json()[0]["target_id"] == m["id"]
    # read-only: no write/delete routes exist for audit entries
    assert client.delete(f"/api/audit-logs/{rows[0]['id']}").status_code in (404, 405)
    assert db.scalar(select(AuditLog.ip)) is not None
