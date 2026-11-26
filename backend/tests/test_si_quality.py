"""SI-I: test cases (numbers, VALIDATES links), runs and results (attempts kept, latest wins), requirement test state and
coverage, VERIFIED needs a passing test, defects (state machine, reopen count, assignee), permissions, scope, guards."""

import io

import pytest

from app.models import Defect, EntityHistory, TestResult, TraceabilityLink
from app.services.si import quality
from tests.test_si_access import uid, user_client
from tests.test_si_req import approve_flow, move


@pytest.fixture
def q(client, db):
    pid = client.post("/api/projects", json={"name": "품질 프로젝트", "project_code": "QAP"}).json()["id"]
    reqs = []
    for t in ("로그인", "계좌 조회", "이체"):
        rid = client.post(f"/api/projects/{pid}/requirements", json={"title": t}).json()["id"]
        move(client, rid, "REVIEW")
        approve_flow(client, client, rid)
        reqs.append(rid)
    draft = client.post(f"/api/projects/{pid}/requirements", json={"title": "초안"}).json()["id"]
    return {"pid": pid, "R": reqs, "DRAFT": draft}


def case(client, pid, title, reqs=(), **kw):
    r = client.post(f"/api/projects/{pid}/test-cases", json={"title": title, "requirement_ids": list(reqs), "expected": "정상"} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def run(client, pid, name, cases=(), **kw):
    r = client.post(f"/api/projects/{pid}/test-runs", json={"name": name, "case_ids": list(cases)} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def rec(client, rid, cid, result, note=None, **kw):
    return client.post(f"/api/test-runs/{rid}/results", json={"test_case_id": cid, "result": result, "note": note} | kw)


def member(client, db, pid, name, role):
    c = user_client(db, name)
    assert client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, name), "project_role": role}).status_code == 201
    return c


def test_cases_numbers_links_and_validation(client, db, q):
    pid, (r1, r2, _) = q["pid"], q["R"]
    c1 = case(client, pid, "로그인 성공", [r1, r1], steps=[" 아이디 입력 ", "", "로그인"], test_level="INTEGRATION")
    assert c1["tc_code"] == "TC-001" and c1["steps"] == ["아이디 입력", "로그인"] and c1["latest_result"] is None
    assert [x["req_code"] for x in c1["requirements"]] == ["REQ-001"]  # the duplicate id made one link
    lk = db.query(TraceabilityLink).filter_by(source_type="TEST_CASE", source_id=c1["id"]).one()
    assert (lk.relation_type, lk.target_id, lk.approval_status, lk.origin) == ("VALIDATES", r1, "CONFIRMED", "USER")
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTQ"}).json()["id"]
    foreign = client.post(f"/api/projects/{other}/requirements", json={"title": "남의 것"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/test-cases", json={"title": "x", "requirement_ids": [foreign]}).status_code == 422
    assert client.post(f"/api/projects/{pid}/test-cases", json={"title": "x", "test_level": "SMOKE"}).status_code == 422
    assert client.post(f"/api/projects/{pid}/test-cases", json={"title": "   "}).status_code == 422
    c2 = case(client, pid, "지울 케이스", [r2])
    assert client.delete(f"/api/test-cases/{c2['id']}").status_code == 204
    assert case(client, pid, "다음")["tc_code"] == "TC-003"  # numbers are never reused
    assert client.get(f"/api/test-cases/{c2['id']}").status_code == 404
    p = client.patch(f"/api/test-cases/{c1['id']}", json={"status": "DEPRECATED", "precondition": None})
    assert p.status_code == 200 and p.json()["status"] == "DEPRECATED"
    assert db.query(EntityHistory).filter_by(target_type="TEST_CASE", target_id=c1["id"], field="status").one().new_value == "DEPRECATED"


def test_run_results_keep_every_attempt(client, db, q):
    pid, (r1, r2, _) = q["pid"], q["R"]
    a, b = case(client, pid, "A", [r1]), case(client, pid, "B", [r2])
    t = run(client, pid, "통합테스트 1차", [a["id"], b["id"]], test_level="INTEGRATION")
    assert t["status"] == "PLANNED" and t["counts"] == {"PASS": 0, "FAIL": 0, "BLOCKED": 0, "NOT_RUN": 2, "total": 2} and t["executed_rate"] == 0
    assert rec(client, t["id"], a["id"], "FAIL").status_code == 422  # a failure needs what went wrong
    r = rec(client, t["id"], a["id"], "FAIL", "오류 메시지 없음")
    assert r.status_code == 201 and r.json()["recorded"]["attempt"] == 1 and r.json()["status"] == "IN_PROGRESS"  # the plan row is filled
    r = rec(client, t["id"], a["id"], "PASS")
    assert r.json()["recorded"]["attempt"] == 2  # a re-run is a new attempt
    d = r.json()
    item = next(x for x in d["items"] if x["case"]["id"] == a["id"])
    assert [x["result"] for x in item["attempts"]] == ["FAIL", "PASS"] and item["latest"]["result"] == "PASS"
    assert d["counts"] == {"PASS": 1, "FAIL": 0, "BLOCKED": 0, "NOT_RUN": 1, "total": 2} and d["executed_rate"] == 0.5
    assert db.query(TestResult).filter_by(test_run_id=t["id"], test_case_id=a["id"]).count() == 2
    assert [x["result"] for x in client.get(f"/api/test-cases/{a['id']}").json()["executions"]] == ["PASS", "FAIL"]
    # executed cases stay in the run, never-executed ones can be taken out
    assert client.delete(f"/api/test-runs/{t['id']}/cases/{a['id']}").status_code == 409
    assert client.delete(f"/api/test-runs/{t['id']}/cases/{b['id']}").status_code == 200
    assert client.delete(f"/api/test-runs/{t['id']}").status_code == 409  # results recorded
    # a finished run takes no results until it is reopened
    assert client.post(f"/api/test-runs/{t['id']}/transition", json={"to": "DONE"}).status_code == 200
    assert rec(client, t["id"], b["id"], "PASS").status_code == 409
    assert client.post(f"/api/test-runs/{t['id']}/cases", json={"case_ids": [b["id"]]}).status_code == 409
    assert client.post(f"/api/test-runs/{t['id']}/transition", json={"to": "PLANNED"}).status_code == 409
    assert client.post(f"/api/test-runs/{t['id']}/transition", json={"to": "IN_PROGRESS"}).status_code == 200
    assert rec(client, t["id"], b["id"], "BLOCKED", "환경 미준비").json()["recorded"]["attempt"] == 1  # added on the fly
    empty = run(client, pid, "빈 차수")
    assert client.delete(f"/api/test-runs/{empty['id']}").status_code == 204


def test_latest_result_across_runs_drives_requirement_state(client, db, q):
    pid, (r1, r2, r3) = q["pid"], q["R"]
    a, b = case(client, pid, "A", [r1]), case(client, pid, "B", [r1, r2])
    t1, t2 = run(client, pid, "1차", [a["id"], b["id"]]), run(client, pid, "2차", [a["id"]])
    rec(client, t1["id"], a["id"], "PASS")
    rec(client, t1["id"], b["id"], "PASS")
    s = client.get(f"/api/projects/{pid}/quality").json()
    assert s["requirements"] | {"by_state": None} == {"total": 4, "counted": 3, "with_test": 2, "coverage": 0.667, "passed": 2, "pass_rate": 0.667,
                                                      "by_state": None}
    assert [x["id"] for x in s["unverified"]] == [r3] and s["unverified"][0]["state"] == "NO_TEST"  # the draft is not counted
    rec(client, t2["id"], a["id"], "FAIL", "회귀")  # a later run fails
    s = client.get(f"/api/projects/{pid}/quality").json()
    st = {x["id"]: x["state"] for x in s["unverified"]}
    assert st == {r1: "FAIL", r3: "NO_TEST"} and s["requirements"]["passed"] == 1  # r2 still passes through B
    assert s["cases"]["by_latest"] == {"PASS": 1, "FAIL": 1, "BLOCKED": 0, "NONE": 0}
    # a deprecated case no longer counts for a requirement
    client.patch(f"/api/test-cases/{a['id']}", json={"status": "DEPRECATED"})
    assert quality.verification(db, db.get(quality.Requirement, r1))["state"] == "PASS"
    matrix = client.get(f"/api/projects/{pid}/trace/matrix").json()
    row = next(x for x in matrix["rows"] if x["id"] == r1)
    assert {x["type"] for x in row["cells"]["test"]} == {"TEST_CASE"} and row["test_state"] == "PASS"
    assert (matrix["summary"]["with_test"], matrix["summary"]["test_rate"]) == (2, 0.667)


def test_states_blocked_and_not_run():
    assert quality._req_state([]) == "NO_TEST"  # noqa: SLF001
    assert quality._req_state([None, None]) == "NOT_RUN"  # noqa: SLF001
    assert quality._req_state(["BLOCKED", None]) == "BLOCKED"  # noqa: SLF001
    assert quality._req_state(["BLOCKED", "PASS"]) == "PASS"  # noqa: SLF001
    assert quality._req_state(["PASS", "FAIL"]) == "FAIL"  # noqa: SLF001


def test_verified_needs_a_passing_test_or_a_reason(client, db, q):
    pid, (r1, r2, _) = q["pid"], q["R"]
    for rid in (r1, r2):
        move(client, rid, "IN_PROGRESS")
        move(client, rid, "IMPLEMENTED")
    det = client.get(f"/api/requirements/{r1}").json()
    assert det["verification"]["state"] == "NO_TEST" and next(m for m in det["transitions"] if m["to"] == "VERIFIED")["note_required"] is True
    r = move(client, r1, "VERIFIED")
    assert r.status_code == 422 and "연결된 검증 테스트 케이스가 없습니다" in r.json()["detail"]
    a = case(client, pid, "A", [r1])
    t = run(client, pid, "1차", [a["id"]])
    assert "아직 수행하지" in move(client, r1, "VERIFIED").json()["detail"]
    rec(client, t["id"], a["id"], "FAIL", "실패")
    assert "실패인 검증 테스트" in move(client, r1, "VERIFIED").json()["detail"]
    rec(client, t["id"], a["id"], "PASS")
    det = client.get(f"/api/requirements/{r1}").json()
    assert det["verification"]["passed"] and next(m for m in det["transitions"] if m["to"] == "VERIFIED")["note_required"] is False
    assert move(client, r1, "VERIFIED").status_code == 200
    h = db.query(EntityHistory).filter_by(target_type="REQUIREMENT", target_id=r1, field="status", new_value="VERIFIED").one()
    assert h.evidence == "검증 테스트 통과: TC-001"
    # without a test the user's own reason is recorded as such
    assert move(client, r2, "VERIFIED", "고객 시연으로 확인").status_code == 200
    h2 = db.query(EntityHistory).filter_by(target_type="REQUIREMENT", target_id=r2, field="status", new_value="VERIFIED").one()
    assert h2.evidence == "테스트 통과 없이 검증 (테스트 없음): 고객 시연으로 확인"
    # a verified requirement whose test fails later shows as a regression
    rec(client, t["id"], a["id"], "FAIL", "다시 실패")
    s = client.get(f"/api/projects/{pid}/quality").json()
    assert [x["id"] for x in s["regressions"]] == [r1]


def test_ready_to_verify_lists_implemented_and_passing(client, db, q):
    pid, (r1, _, _) = q["pid"], q["R"]
    move(client, r1, "IN_PROGRESS")
    move(client, r1, "IMPLEMENTED")
    a = case(client, pid, "A", [r1])
    t = run(client, pid, "1차", [a["id"]])
    rec(client, t["id"], a["id"], "PASS")
    assert [x["id"] for x in client.get(f"/api/projects/{pid}/quality").json()["ready_to_verify"]] == [r1]


def test_defect_lifecycle_assignee_and_reopen(client, db, q):
    pid, (r1, _, _) = q["pid"], q["R"]
    dev = member(client, db, pid, "dev", "MEMBER")
    other = member(client, db, pid, "other", "MEMBER")
    a = case(client, pid, "A", [r1])
    t = run(client, pid, "1차", [a["id"]])
    res = rec(client, t["id"], a["id"], "FAIL", "잔액 오류").json()["recorded"]
    d = client.post(f"/api/projects/{pid}/defects", json={"title": "잔액 표시 오류", "severity": "CRITICAL", "found_in_result_id": res["id"],
                                                          "assignee_user_id": uid(db, "dev")})
    assert d.status_code == 201, d.text
    d = d.json()
    assert d["df_code"] == "DF-001" and d["status"] == "NEW" and d["found_in"]["tc_code"] == "TC-001" and d["found_in"]["run_name"] == "1차"
    did = d["id"]
    go = lambda c, to, note=None: c.post(f"/api/defects/{did}/transition", json={"to": to, "note": note})  # noqa: E731
    assert go(dev, "OPEN").status_code == 403  # triage is for PM·PL·TESTER
    assert go(client, "OPEN").status_code == 200
    assert go(other, "IN_PROGRESS").status_code == 403  # not the assignee
    assert go(dev, "IN_PROGRESS").status_code == 200
    assert go(dev, "RESOLVED").status_code == 422  # what was done
    assert go(dev, "RESOLVED", "계산식 수정").status_code == 200
    row = db.get(Defect, did)
    db.refresh(row)
    assert row.resolution == "계산식 수정" and row.resolved_at is not None
    assert go(dev, "VERIFIED").status_code == 403
    assert go(client, "CLOSED").status_code == 409  # RESOLVED → CLOSED skips verification
    assert go(client, "REOPENED").status_code == 422
    assert go(client, "REOPENED", "재현됨").status_code == 200
    db.refresh(row)
    assert (row.reopen_count, row.resolved_at) == (1, None)
    for to, note in (("IN_PROGRESS", None), ("RESOLVED", "다시 수정"), ("VERIFIED", None), ("CLOSED", None)):
        assert go(client, to, note).status_code == 200, to
    assert client.patch(f"/api/defects/{did}", json={"title": "바꿈"}).status_code == 409  # closed
    s = client.get(f"/api/projects/{pid}/quality").json()
    assert [x["df_code"] for x in s["defects"]["reopened"]] == ["DF-001"] and s["defects"]["open"] == 0
    # the defect ↔ result link is derived (kept on the defect), not stored twice
    links = client.get(f"/api/projects/{pid}/links/of/DEFECT/{did}").json()["links"]
    assert [(x["relation"], x["other"]["type"], x["origin"]) for x in links] == [("DERIVED_FROM", "TEST_RESULT", "SYSTEM")]
    r = client.post(f"/api/projects/{pid}/links", json={"source_type": "DEFECT", "source_id": did, "relation_type": "DERIVED_FROM",
                                                        "target_type": "TEST_RESULT", "target_id": res["id"]})
    assert r.status_code == 422
    # only a new defect can be removed
    d2 = client.post(f"/api/projects/{pid}/defects", json={"title": "중복"}).json()
    assert dev.delete(f"/api/defects/{d2['id']}").status_code == 403
    assert client.delete(f"/api/defects/{d2['id']}").status_code == 204
    assert client.delete(f"/api/defects/{did}").status_code == 409
    assert client.post(f"/api/defects/{d2['id']}/transition", json={"to": "OPEN"}).status_code == 404


def test_defect_rejected_and_reported_from_any_result(client, db, q):
    pid = q["pid"]
    d = client.post(f"/api/projects/{pid}/defects", json={"title": "결함 아님"}).json()
    assert client.post(f"/api/defects/{d['id']}/transition", json={"to": "REJECTED"}).status_code == 422
    assert client.post(f"/api/defects/{d['id']}/transition", json={"to": "REJECTED", "note": "사양"}).status_code == 200
    a = case(client, pid, "A")
    t = run(client, pid, "1차", [a["id"]])
    plan = db.query(TestResult).filter_by(test_run_id=t["id"]).one()
    r = client.post(f"/api/projects/{pid}/defects", json={"title": "x", "found_in_result_id": plan.id})
    assert r.status_code == 422  # a plan row was never executed
    assert client.post(f"/api/projects/{pid}/defects", json={"title": "x", "severity": "BLOCKER"}).status_code == 422


def test_repeated_failures(client, db, q):
    pid = q["pid"]
    a, b = case(client, pid, "A"), case(client, pid, "B")
    t1, t2 = run(client, pid, "1차", [a["id"], b["id"]]), run(client, pid, "2차", [a["id"]])
    rec(client, t1["id"], a["id"], "FAIL", "1")
    rec(client, t1["id"], b["id"], "FAIL", "1")
    rec(client, t2["id"], a["id"], "FAIL", "2")
    rec(client, t2["id"], a["id"], "PASS")
    rep = client.get(f"/api/projects/{pid}/quality").json()["repeated_fail_cases"]
    assert [(x["tc_code"], x["fail_count"], x["latest_result"]) for x in rep] == [("TC-001", 2, "PASS")]


def test_permissions_and_scope(client, db, q):
    pid, (r1, _, _) = q["pid"], q["R"]
    mem = member(client, db, pid, "mem", "MEMBER")
    tester = member(client, db, pid, "qa", "TESTER")
    assert mem.post(f"/api/projects/{pid}/test-cases", json={"title": "x"}).status_code == 403
    c = tester.post(f"/api/projects/{pid}/test-cases", json={"title": "테스터 케이스", "requirement_ids": [r1]})
    assert c.status_code == 201
    cid = c.json()["id"]
    assert mem.post(f"/api/projects/{pid}/test-runs", json={"name": "x"}).status_code == 403
    t = run(tester, pid, "1차", [cid])
    assert mem.patch(f"/api/test-cases/{cid}", json={"title": "y"}).status_code == 403
    assert rec(mem, t["id"], cid, "PASS").status_code == 201  # anyone in the project records results
    assert mem.post(f"/api/projects/{pid}/defects", json={"title": "구성원 등록"}).status_code == 201
    assert mem.get(f"/api/test-runs/{t['id']}").json()["can"] == {"edit": False, "record": True, "delete": False, "transitions": []}
    out = user_client(db, "outsider")
    for path in ("test-cases", "test-runs", "defects", "quality"):
        assert out.get(f"/api/projects/{pid}/{path}").status_code == 404, path
    assert out.get(f"/api/test-cases/{cid}").status_code == 404
    assert out.get(f"/api/test-runs/{t['id']}").status_code == 404
    assert rec(out, t["id"], cid, "PASS").status_code == 404
    assert out.get("/api/defects").json() == [] and out.get("/api/quality").json() == []
    assert [x["df_code"] for x in mem.get("/api/defects").json()] == ["DF-001"]
    row = next(x for x in client.get("/api/quality").json() if x["id"] == pid)
    assert row | {"id": None} == {"id": None, "name": "품질 프로젝트", "project_code": "QAP", "status": row["status"], "coverage": 0.333, "pass_rate": 0.333,
                                  "counted": 3, "open_defects": 1, "critical_open": 0, "cases": 1}
    port = next(x for x in client.get("/api/portfolio").json()["projects"] if x["id"] == pid)
    assert port["quality"]["coverage"] == 0.333


def test_guards_documents_project_delete_and_other_projects(client, db, q):
    pid = q["pid"]
    a = case(client, pid, "A")
    t = run(client, pid, "1차", [a["id"]])
    doc = client.post(f"/api/projects/{pid}/documents", files={"file": ("shot.txt", io.BytesIO(b"evidence screenshot text"), "text/plain")}).json()["id"]
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTQ"}).json()["id"]
    foreign = client.post(f"/api/projects/{other}/documents", files={"file": ("x.txt", io.BytesIO(b"other project file"), "text/plain")}).json()["id"]
    assert rec(client, t["id"], a["id"], "PASS", evidence_document_id=foreign).status_code == 422
    r = rec(client, t["id"], a["id"], "PASS", evidence_document_id=doc)
    assert r.status_code == 201
    item = r.json()["items"][0]
    assert item["latest"]["evidence_filename"] == "shot.txt"
    assert client.delete(f"/api/knowledge-documents/{doc}").status_code == 409
    assert client.patch(f"/api/knowledge-documents/{doc}", json={"project_id": other}).status_code == 409
    assert client.delete(f"/api/test-cases/{a['id']}").status_code == 409  # has results: deprecate instead
    client.patch(f"/api/test-cases/{a['id']}", json={"status": "DEPRECATED"})
    t2 = run(client, pid, "2차")
    assert client.post(f"/api/test-runs/{t2['id']}/cases", json={"case_ids": [a["id"]]}).status_code == 422
    assert rec(client, t2["id"], a["id"], "PASS").status_code == 409  # not in this run and no longer used
    assert rec(client, t["id"], a["id"], "PASS").status_code == 201  # where it already ran, a re-run is still recorded
    oc = case(client, other, "남의 케이스")
    assert client.post(f"/api/test-runs/{t2['id']}/cases", json={"case_ids": [oc["id"]]}).status_code == 422
    assert rec(client, t2["id"], oc["id"], "PASS").status_code == 422
    assert client.post(f"/api/projects/{pid}/test-runs", json={"name": "x", "planned_start": "2026-12-10", "planned_end": "2026-12-01"}).status_code == 422
    pre = client.get(f"/api/projects/{other}/delete-preview").json()
    assert "테스트·결함 기록 1건" in pre["blocked_reason"]
    assert client.delete(f"/api/projects/{other}", params={"confirm_code": "OTQ"}).status_code == 409


def test_trace_objects_and_change_impact_retest(client, db, q):
    pid, (r1, _, _) = q["pid"], q["R"]
    a = case(client, pid, "로그인 케이스", [r1])
    t = run(client, pid, "1차", [a["id"]])
    res = rec(client, t["id"], a["id"], "PASS").json()["recorded"]
    links = client.get(f"/api/projects/{pid}/links/of/TEST_CASE/{a['id']}").json()["links"]
    assert {(x["relation"], x["other"]["type"], x["origin"]) for x in links} == {("VALIDATES", "REQUIREMENT", "USER"), ("VALIDATES", "TEST_RESULT", "SYSTEM")}
    lab = next(x for x in links if x["other"]["type"] == "TEST_RESULT")["other"]["label"]
    assert lab == "TC-001 · 1차 1회차 통과" and res["id"] == next(x for x in links if x["other"]["type"] == "TEST_RESULT")["other"]["id"]
    # a plan row (never executed) is not an object one can link to
    b = case(client, pid, "실행 전 케이스")
    client.post(f"/api/test-runs/{t['id']}/cases", json={"case_ids": [b["id"]]})
    plan = db.query(TestResult).filter_by(test_run_id=t["id"], test_case_id=b["id"]).one()
    r = client.post(f"/api/projects/{pid}/links", json={"source_type": "REQUIREMENT", "source_id": r1, "relation_type": "EVIDENCED_BY",
                                                        "target_type": "TEST_RESULT", "target_id": plan.id})
    assert r.status_code == 404
    assert client.post(f"/api/projects/{pid}/links", json={"source_type": "REQUIREMENT", "source_id": r1, "relation_type": "EVIDENCED_BY",
                                                           "target_type": "TEST_RESULT", "target_id": res["id"]}).status_code == 201
    g = client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 2}).json()
    assert f"TEST_RESULT:{res['id']}" in {n["key"] for n in g["nodes"]}
    # a rule-based change impact walks to the test case and proposes a re-test
    cr = client.post(f"/api/projects/{pid}/change-requests", json={"title": "로그인 변경", "targets": [{"type": "REQUIREMENT", "id": r1}]}).json()["id"]
    client.post(f"/api/change-requests/{cr}/transition", json={"to": "SUBMITTED"})
    client.post(f"/api/change-requests/{cr}/analyze")
    imp = client.get(f"/api/change-requests/{cr}").json()["impacts"]
    assert any(i["target_type"] == "TEST_CASE" and i["impact_kind"] == "RETEST" for i in imp), imp
