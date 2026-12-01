"""Role-based workspace PHASE 7: test run execution view, retest queue, requirement coverage.

The views only read; recording results, registering defects and moving defects go through the SI-I routes."""

from __future__ import annotations

import pytest

from app.models import Requirement
from tests.test_si_access import uid, user_client


@pytest.fixture
def w(client, db):
    ids = {k: client.post("/api/projects", json={"name": f"{k} 품질", "project_code": f"QF{k}"}).json()["id"] for k in "AB"}
    cs = {n: user_client(db, n) for n in ("qa", "dev", "out")}
    A = ids["A"]
    for n, role in (("qa", "TESTER"), ("dev", "DEVELOPER")):
        assert client.post(f"/api/projects/{A}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    r1 = Requirement(project_id=A, req_no=1, req_code="REQ-001", title="결제 응답", status="APPROVED", created_by="qa")
    r2 = Requirement(project_id=A, req_no=2, req_code="REQ-002", title="테스트 없는 요구", status="IMPLEMENTED", created_by="qa")
    r3 = Requirement(project_id=A, req_no=3, req_code="REQ-003", title="초안", status="DRAFT", created_by="qa")
    db.add_all([r1, r2, r3])
    db.commit()
    qa = cs["qa"]
    c1 = qa.post(f"/api/projects/{A}/test-cases", json={"title": "결제 시간 초과", "steps": ["결제 요청", "5초 대기"], "expected": "안내 문구",
                                                         "requirement_ids": [r1.id]})
    assert c1.status_code == 201, c1.text
    c2 = qa.post(f"/api/projects/{A}/test-cases", json={"title": "결제 정상", "steps": ["결제"], "expected": "완료"})
    run = qa.post(f"/api/projects/{A}/test-runs", json={"name": "1차 통합", "case_ids": [c1.json()["id"], c2.json()["id"]]})
    assert run.status_code == 201, run.text
    return {**ids, **cs, "c1": c1.json()["id"], "c2": c2.json()["id"], "run": run.json()["id"], "r1": r1.id}


def _record(c, w, case, result, note=None):
    r = c.post(f"/api/test-runs/{w['run']}/results", json={"test_case_id": case, "result": result, "note": note})
    assert r.status_code == 201, r.text
    return r.json()["recorded"]["id"]


def test_execution_view_walks_the_run(client, w):
    qa = w["qa"]
    v = qa.get(f"/api/test-runs/{w['run']}/execute").json()
    first = v["items"][0]["case"]
    assert (first["tc_code"], first["steps"], first["expected"], first["requirements"]) == ("TC-001", ["결제 요청", "5초 대기"], "안내 문구", ["REQ-001"])
    assert v["next_case_id"] == w["c1"] and v["progress"] == {"total": 2, "done": 0, "rate": 0.0} and v["can"]["record"] and v["project"]["code"] == "QFA"
    rid = _record(qa, w, w["c1"], "FAIL", "안내 문구 없음")
    d = qa.post(f"/api/projects/{w['A']}/defects", json={"title": "시간 초과 안내 없음", "found_in_result_id": rid})
    assert d.status_code == 201
    v = qa.get(f"/api/test-runs/{w['run']}/execute").json()
    assert v["next_case_id"] == w["c2"] and v["progress"]["done"] == 1
    assert [x["df_code"] for x in v["items"][0]["latest"]["defects"]] == ["DF-001"]
    assert w["dev"].get(f"/api/test-runs/{w['run']}/execute").json()["can"]["record"] is True  # every role records results
    assert w["out"].get(f"/api/test-runs/{w['run']}/execute").status_code in (403, 404)
    assert qa.post(f"/api/test-runs/{w['run']}/transition", json={"to": "DONE"}).status_code == 200
    done = qa.get(f"/api/test-runs/{w['run']}/execute").json()
    assert done["can"]["record"] is False and done["closed_note"]


def test_retest_queue_follows_the_case_after_the_fix(client, db, w):
    qa, dev = w["qa"], w["dev"]
    rid = _record(qa, w, w["c1"], "FAIL", "안내 문구 없음")
    did = qa.post(f"/api/projects/{w['A']}/defects", json={"title": "시간 초과 안내 없음", "found_in_result_id": rid}).json()["id"]
    assert qa.post(f"/api/defects/{did}/transition", json={"to": "OPEN"}).status_code == 200
    assert qa.patch(f"/api/defects/{did}", json={"assignee_user_id": uid(db, "dev")}).status_code == 200
    assert dev.post(f"/api/defects/{did}/transition", json={"to": "IN_PROGRESS"}).status_code == 200
    assert qa.get("/api/quality/retest").json() == []  # not resolved yet
    assert dev.post(f"/api/defects/{did}/transition", json={"to": "RESOLVED", "note": "안내 문구 추가"}).status_code == 200

    q = qa.get("/api/quality/retest").json()
    assert [(x["df_code"], x["hint"], x["can_decide"], x["run_open"]) for x in q] == [("DF-001", "NOT_RETESTED", True, True)]
    assert q[0]["execute_href"] == f"/quality/runs/{w['run']}?case={w['c1']}" and q[0]["resolution"] == "안내 문구 추가"
    assert dev.get("/api/quality/retest").json()[0]["can_decide"] is False  # the developer cannot verify their own fix
    _record(qa, w, w["c1"], "FAIL", "여전히 없음")
    assert qa.get("/api/quality/retest").json()[0]["hint"] == "FAILED_AFTER"
    _record(qa, w, w["c1"], "PASS")
    item = qa.get("/api/quality/retest").json()[0]
    assert item["hint"] == "PASSED_AFTER" and item["retest"]["result"] == "PASS" and item["retest"]["run_name"] == "1차 통합"
    assert qa.post(f"/api/defects/{did}/transition", json={"to": "VERIFIED"}).status_code == 200  # the decision, through the existing route
    assert qa.get("/api/quality/retest").json() == []
    assert dev.get("/api/quality/retest", params={"project": w["B"]}).status_code == 404
    assert w["out"].get("/api/quality/retest").json() == []


def test_coverage_lists_every_counted_requirement(client, w):
    qa = w["qa"]
    cov = qa.get(f"/api/projects/{w['A']}/quality/coverage").json()
    assert [(r["req_code"], r["state"]) for r in cov["rows"]] == [("REQ-002", "NO_TEST"), ("REQ-001", "NOT_RUN")]  # REQ-003 is a draft
    assert cov["counted"] == 2 and cov["coverage"] == 0.5 and cov["pass_rate"] == 0.0
    _record(qa, w, w["c1"], "FAIL", "실패")
    cov = qa.get(f"/api/projects/{w['A']}/quality/coverage").json()
    assert cov["rows"][0]["req_code"] == "REQ-001" and cov["rows"][0]["state"] == "FAIL" and cov["rows"][0]["cases"][0]["tc_code"] == "TC-001"
    summary = qa.get(f"/api/projects/{w['A']}/quality").json()["requirements"]
    assert (summary["coverage"], summary["counted"]) == (cov["coverage"], cov["counted"])  # same numbers as the quality summary
    assert w["out"].get(f"/api/projects/{w['A']}/quality/coverage").status_code in (403, 404)
