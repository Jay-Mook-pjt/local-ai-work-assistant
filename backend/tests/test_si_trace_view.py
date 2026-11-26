"""SI-G: traceability matrix (columns, coverage, gaps), graph (depth, proposals, limits), proposals and integrity
views, portfolio coverage, scope."""

from datetime import date

import pytest

from app.models import Meeting, Project
from app.services.si import trace, trace_view
from tests.test_continuity_rules import meeting
from tests.test_si_access import user_client
from tests.test_si_deliverable import seeded  # noqa: F401
from tests.test_si_req import approve_flow, move


@pytest.fixture
def g(client, db, seeded):  # noqa: F811
    pid = client.post("/api/projects", json={"name": "추적 프로젝트", "project_code": "TRV"}).json()["id"]
    req = lambda t: client.post(f"/api/projects/{pid}/requirements", json={"title": t}).json()["id"]  # noqa: E731
    r1, r2, r3, r4, r5 = req("계약 조회"), req("계약 상세"), req("초안 요구"), req("기각된 요구"), req("구현 없는 요구")
    for r in (r1, r2, r5):
        move(client, r, "REVIEW")
        approve_flow(client, client, r)
    move(client, r4, "REVIEW")
    move(client, r4, "REJECTED", "범위 밖")
    m, (t1,) = meeting(db, db.get(Project, pid), date(2026, 11, 20), "요구 회의", tasks=[("조회 쿼리", "김", "미확인", "PENDING", None)])
    db.commit()
    wbs = lambda t, **kw: client.post(f"/api/projects/{pid}/wbs", json={"title": t} | kw).json()["id"]  # noqa: E731
    w1, w2, s = wbs("조회 개발"), wbs("무관 작업"), wbs("요약")
    s1 = wbs("요약 하위", parent_id=s)
    dl = lambda t, code: client.post(f"/api/projects/{pid}/deliverables", json={"title": t, "type_id": seeded[code]}).json()["id"]  # noqa: E731
    dd, dd2, dt, do = dl("기능 설계서", "FUNCTIONAL_DESIGN"), dl("프로그램 설계서", "PROGRAM_DESIGN"), dl("테스트 계획서", "TEST_PLAN"), dl("주간보고", "WEEKLY_REPORT")
    dl("요구사항 정의서", "REQUIREMENTS_SPEC")  # an analysis-phase type that is not a design document: never an "orphan design"
    c = client.post(f"/api/projects/{pid}/change-requests", json={"title": "변경", "targets": []}).json()["id"]
    L = lambda s_, r, t: client.post(f"/api/projects/{pid}/links", json={"source_type": s_[0], "source_id": s_[1], "relation_type": r,  # noqa: E731
                                                                          "target_type": t[0], "target_id": t[1]})
    for s_, r, t in ((("WBS", w1), "IMPLEMENTS", ("REQUIREMENT", r1)), (("TASK", t1.id), "IMPLEMENTS", ("REQUIREMENT", r1)),
                     (("DELIVERABLE", dd), "IMPLEMENTS", ("REQUIREMENT", r1)), (("DELIVERABLE", dt), "IMPLEMENTS", ("REQUIREMENT", r1)),
                     (("REQUIREMENT", r1), "DERIVED_FROM", ("MEETING", m.id)), (("REQUIREMENT", r1), "CHANGED_BY", ("CHANGE_REQUEST", c)),
                     (("REQUIREMENT", r2), "DEPENDS_ON", ("REQUIREMENT", r1)), (("DELIVERABLE", do), "IMPLEMENTS", ("REQUIREMENT", r2))):
        assert L(s_, r, t).status_code == 201
    trace.create_link(db, pid, source_type="WBS", source_id=w2, relation="IMPLEMENTS", target_type="REQUIREMENT", target_id=r2, by="ai", origin="AI",
                      confidence=0.6)
    return {"pid": pid, "R": [r1, r2, r3, r4, r5], "M": m.id, "T1": t1.id, "W1": w1, "W2": w2, "S": s, "S1": s1, "DD": dd, "DD2": dd2, "DT": dt, "DO": do, "C": c}


def ids(cell):
    return sorted(x["id"] for x in cell)


def test_matrix_columns(client, db, g):
    m = client.get(f"/api/projects/{g['pid']}/trace/matrix").json()
    rows = {r["id"]: r for r in m["rows"]}
    r1, r2 = rows[g["R"][0]]["cells"], rows[g["R"][1]]["cells"]
    assert ids(r1["source"]) == [g["M"]] and ids(r1["design"]) == [g["DD"]] and ids(r1["test"]) == [g["DT"]]  # test-phase document → test column
    assert ids(r1["development"]) == sorted([g["W1"], g["T1"]]) and ids(r1["change"]) == [g["C"]] and ids(r1["related"]) == [g["R"][1]]
    assert ids(r2["development"]) == [g["DO"]]  # a non-design/test deliverable implementing it
    assert g["W2"] not in ids(r2["development"])  # an AI proposal is not counted
    assert ids(r2["related"]) == [g["R"][0]]
    assert [r["req_code"] for r in m["rows"]] == ["REQ-001", "REQ-002", "REQ-003", "REQ-004", "REQ-005"]
    assert m["test_available"] is True and rows[g["R"][0]]["test_state"] == "NO_TEST"  # SI-I: a test-phase document is not a test case


def test_coverage_and_gaps(client, db, g):
    m = client.get(f"/api/projects/{g['pid']}/trace/matrix").json()
    s = m["summary"]
    assert (s["requirements"], s["counted"]) == (5, 3)  # approved R1, R2, R5
    assert (s["with_development"], s["development_rate"]) == (2, 0.667)
    assert (s["with_design"], s["design_rate"]) == (1, 0.333)
    assert (s["with_source"], s["source_rate"]) == (1, 0.25)  # rejected R4 left out of the base
    assert [x["id"] for x in m["gaps"]["no_development"]] == [g["R"][4]]
    assert sorted(x["id"] for x in m["gaps"]["orphan_wbs"]) == sorted([g["W2"], g["S1"]])  # summaries are not work items; the proposal does not count
    assert [x["id"] for x in m["gaps"]["orphan_design"]] == [g["DD2"]]
    # confirming the proposal closes the gap
    lk = trace.list_links(db, g["pid"], status="PROPOSED")[0]
    client.post(f"/api/links/{lk.id}/decision", json={"approve": True})
    m2 = client.get(f"/api/projects/{g['pid']}/trace/matrix").json()
    assert g["W2"] not in [x["id"] for x in m2["gaps"]["orphan_wbs"]]
    assert g["W2"] in ids(next(r for r in m2["rows"] if r["id"] == g["R"][1])["cells"]["development"])


def test_graph_depth_proposals_and_limits(client, db, g, monkeypatch):
    pid, r1 = g["pid"], g["R"][0]
    one = client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 1}).json()
    keys = {n["key"] for n in one["nodes"]}
    expect = {f"REQUIREMENT:{r1}", f"MEETING:{g['M']}", f"WBS:{g['W1']}", f"TASK:{g['T1']}", f"DELIVERABLE:{g['DD']}", f"DELIVERABLE:{g['DT']}",
              f"CHANGE_REQUEST:{g['C']}", f"REQUIREMENT:{g['R'][1]}"}
    assert keys == expect and one["root"] == f"REQUIREMENT:{r1}" and not one["truncated"]
    e = next(x for x in one["edges"] if x["source"] == f"WBS:{g['W1']}")
    assert (e["target"], e["relation"], e["origin"]) == (f"REQUIREMENT:{r1}", "IMPLEMENTS", "USER")
    two = client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 2}).json()
    keys2 = {n["key"] for n in two["nodes"]}
    assert f"DELIVERABLE:{g['DO']}" in keys2 and f"WBS:{g['W2']}" not in keys2  # reached through REQ-002; the proposal is hidden
    assert {n["key"]: n["depth"] for n in two["nodes"]}[f"DELIVERABLE:{g['DO']}"] == 2
    task_meeting = f"MEETING:{db.get(Meeting, g['M']).id}"
    assert task_meeting in keys2
    withp = client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 2, "include_proposed": True}).json()
    assert f"WBS:{g['W2']}" in {n["key"] for n in withp["nodes"]}
    assert next(x for x in withp["edges"] if x["source"] == f"WBS:{g['W2']}")["approval_status"] == "PROPOSED"
    assert client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 4}).status_code == 422
    assert client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": "0" * 32}).status_code == 404
    monkeypatch.setattr(trace_view, "MAX_NODES", 3)
    small = client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": r1, "depth": 2}).json()
    assert len(small["nodes"]) == 3 and small["truncated"] is True
    assert all(x["source"] in {n["key"] for n in small["nodes"]} and x["target"] in {n["key"] for n in small["nodes"]} for x in small["edges"])


def test_proposals_integrity_scope_and_portfolio(client, db, g):
    pid = g["pid"]
    props = client.get(f"/api/projects/{pid}/trace/proposals").json()
    assert len(props) == 1 and props[0]["source"]["label"] == "무관 작업" and props[0]["target"]["label"].startswith("REQ-002") and props[0]["valid"]
    assert props[0]["relation_label"] == "구현" and props[0]["confidence"] == 0.6
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    db.get(Meeting, g["M"]).project_id = other  # the meeting moves away
    db.commit()
    rep = client.get(f"/api/projects/{pid}/trace/integrity").json()
    p = rep["problems"][0]
    assert (p["problem"], p["type_label"], p["relation_label"], p["other_label"]) == ("OTHER_PROJECT", "회의", "도출", "REQ-001 계약 조회")
    m = client.get(f"/api/projects/{pid}/trace/matrix").json()
    assert next(r for r in m["rows"] if r["id"] == g["R"][0])["cells"]["source"] == []  # not shown in this project any more
    row = next(r for r in client.get("/api/portfolio").json()["projects"] if r["id"] == pid)
    assert row["trace"] == {"requirements": 5, "counted": 3, "development_rate": 0.667, "no_development": 1, "proposed_links": 1}
    out = user_client(db, "out")
    for path in ("matrix", "proposals", "integrity"):
        assert out.get(f"/api/projects/{pid}/trace/{path}").status_code == 404
    assert out.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": g["R"][0]}).status_code == 404


def test_empty_project(client, db):
    pid = client.post("/api/projects", json={"name": "빈", "project_code": "EMP"}).json()["id"]
    m = client.get(f"/api/projects/{pid}/trace/matrix").json()
    assert m["rows"] == [] and m["summary"]["development_rate"] is None and m["gaps"] == {"no_development": [], "orphan_wbs": [], "orphan_design": []}


def test_rejected_requirements_and_foreign_roots_are_left_out(client, db, g):
    pid = g["pid"]
    r = client.post(f"/api/projects/{pid}/links", json={"source_type": "REQUIREMENT", "source_id": g["R"][3], "relation_type": "DERIVED_FROM",
                                                          "target_type": "MEETING", "target_id": g["M"]})
    assert r.status_code == 201
    s = client.get(f"/api/projects/{pid}/trace/matrix").json()["summary"]
    assert (s["with_source"], s["source_rate"]) == (1, 0.25)  # the rejected one's source does not count
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    foreign = client.post(f"/api/projects/{other}/requirements", json={"title": "다른 요구"}).json()["id"]
    assert client.get(f"/api/projects/{pid}/trace/graph", params={"type": "REQUIREMENT", "id": foreign}).status_code == 404
