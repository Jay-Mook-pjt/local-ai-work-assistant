"""SI-E: change requests — targets, states, the traceability impact walk, confirmation, approval effects,
schedule what-if, permissions."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import ActionItem, ApprovalRequest, ChangeImpact, Project, Requirement, TraceabilityLink, WbsItem
from tests.test_continuity_rules import meeting
from tests.test_si_access import uid, user_client
from tests.test_si_req import approve_flow, move, new

D = date.today() + timedelta(days=10)


@pytest.fixture
def g(client, db):
    pid = client.post("/api/projects", json={"name": "변경 프로젝트", "project_code": "CRP"}).json()["id"]
    team = {}
    for name, role in (("pl", "PL"), ("kim", "MEMBER"), ("lee", "MEMBER")):
        team[name] = user_client(db, name)
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, name), "project_role": role})
    ra = new(client, pid, "계약 조회")
    rb = new(client, pid, "계약 상세")
    move(client, ra["id"], "REVIEW")
    approve_flow(client, client, ra["id"])  # A is approved
    mk = lambda t, **kw: client.post(f"/api/projects/{pid}/wbs", json={"title": t} | kw).json()["id"]  # noqa: E731
    w1 = mk("조회 화면 개발", planned_start=D.isoformat(), planned_end=(D + timedelta(days=4)).isoformat())
    w2 = mk("조회 화면 테스트", planned_start=(D + timedelta(days=5)).isoformat(), planned_end=(D + timedelta(days=7)).isoformat())
    w3 = mk("무관한 작업", planned_start=D.isoformat(), planned_end=(D + timedelta(days=2)).isoformat())
    client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": w1, "successor_id": w2})
    _, (t1,) = meeting(db, db.get(Project, pid), date(2026, 11, 20), "1차", tasks=[("조회 쿼리 작성", "김", "미확인", "PENDING", None)])
    db.commit()
    client.post(f"/api/wbs/{w1}/tasks/{t1.id}")
    L = lambda s, r, t: client.post(f"/api/projects/{pid}/links", json={"source_type": s[0], "source_id": s[1], "relation_type": r,  # noqa: E731
                                                                         "target_type": t[0], "target_id": t[1]})
    assert L(("WBS", w1), "IMPLEMENTS", ("REQUIREMENT", ra["id"])).status_code == 201
    assert L(("REQUIREMENT", rb["id"]), "DEPENDS_ON", ("REQUIREMENT", ra["id"])).status_code == 201
    from app.services.si import trace

    trace.create_link(db, pid, source_type="WBS", source_id=w3, relation="IMPLEMENTS", target_type="REQUIREMENT", target_id=ra["id"], by="ai", origin="AI")
    return {"pid": pid, "team": team, "A": ra["id"], "B": rb["id"], "W1": w1, "W2": w2, "W3": w3, "T1": t1.id}


def cr(client, pid, targets, **kw):
    r = client.post(f"/api/projects/{pid}/change-requests", json={"title": "청약 내역 추가", "reason": "고객 요청", "targets": targets} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def go(client, cid, to, note=None):
    return client.post(f"/api/change-requests/{cid}/transition", json={"to": to, "note": note})


def impacts(client, cid):
    return {(i["target_type"], i["target_id"]): i for i in client.get(f"/api/change-requests/{cid}").json()["impacts"]}


def test_create_targets_and_numbering(client, db, g):
    c = cr(g["team"]["kim"], g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])  # any member may raise one
    assert (c["cr_code"], c["status"], c["requester_name"], c["requested_at"]) == ("CR-001", "DRAFT", "kim", date.today().isoformat())
    im = impacts(client, c["id"])
    assert im[("REQUIREMENT", g["A"])]["origin"] == "USER" and im[("REQUIREMENT", g["A"])]["status"] == "CONFIRMED" and im[("REQUIREMENT", g["A"])]["depth"] == 0
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    ro = new(client, other)
    r = client.post(f"/api/projects/{g['pid']}/change-requests", json={"title": "x", "targets": [{"type": "REQUIREMENT", "id": ro["id"]}]})
    assert r.status_code == 422
    r = client.post(f"/api/projects/{g['pid']}/change-requests", json={"title": "x", "targets": [{"type": "MEETING", "id": "0" * 32}]})
    assert r.status_code == 422
    assert cr(client, g["pid"], [])["cr_code"] == "CR-002"
    assert client.post(f"/api/projects/{g['pid']}/change-requests", json={"title": "x", "estimated_days": 400}).status_code == 422


def test_states_and_who_may_move_them(client, db, g):
    kim, lee, pl = g["team"]["kim"], g["team"]["lee"], g["team"]["pl"]
    c = cr(kim, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])["id"]
    assert lee.patch(f"/api/change-requests/{c}", json={"title": "남의 것"}).status_code == 403
    assert kim.patch(f"/api/change-requests/{c}", json={"title": "청약 내역 조회 추가"}).status_code == 200  # own draft
    assert go(lee, c, "SUBMITTED").status_code == 403
    assert go(kim, c, "SUBMITTED").status_code == 200
    assert kim.patch(f"/api/change-requests/{c}", json={"title": "x"}).status_code == 403  # no longer a draft
    assert go(kim, c, "REVIEW").status_code == 403
    assert go(pl, c, "REVIEW").status_code == 200
    assert go(client, c, "APPROVED").status_code == 422
    assert go(pl, c, "REJECTED", "범위 밖").status_code == 403  # PM only
    assert go(client, c, "REJECTED").status_code == 422
    r = go(client, c, "REJECTED", "계약 범위 밖")
    assert r.json()["status"] == "REJECTED" and r.json()["decision_note"] == "계약 범위 밖"
    assert client.patch(f"/api/change-requests/{c}", json={"title": "x"}).status_code == 409
    c2 = cr(kim, g["pid"], [])["id"]
    assert go(kim, c2, "WITHDRAWN").status_code == 422 and go(kim, c2, "WITHDRAWN", "중복").json()["status"] == "WITHDRAWN"


def test_impact_walk_follows_confirmed_links_only(client, db, g):
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])["id"]
    assert client.post(f"/api/change-requests/{c}/analyze").status_code == 409  # a draft
    go(client, c, "SUBMITTED")
    res = client.post(f"/api/change-requests/{c}/analyze").json()
    assert res["added"] == 4 and res["proposed"] == 4
    im = impacts(client, c)
    w1, b, w2, t1 = (im[("WBS", g["W1"])], im[("REQUIREMENT", g["B"])], im[("WBS", g["W2"])], im[("TASK", g["T1"])])
    assert (w1["impact_kind"], w1["depth"], w1["confidence"], w1["origin"], w1["status"]) == ("RESCHEDULE", 1, 0.8, "RULE", "PROPOSED")
    assert (b["impact_kind"], b["depth"]) == ("REVIEW", 1)
    assert (w2["impact_kind"], w2["depth"], w2["confidence"]) == ("RESCHEDULE", 2, 0.6)  # successor of W1
    assert (t1["impact_kind"], t1["depth"]) == ("MODIFY", 2)  # the meeting task linked to W1
    assert [p["type"] for p in w2["evidence"]["path"]] == ["REQUIREMENT", "WBS", "WBS"]
    assert ("WBS", g["W3"]) not in im  # only an AI proposal links W3 — not followed until confirmed
    # dismiss one, confirm one; analyse again after a link is removed
    imp = db.scalar(select(ChangeImpact).where(ChangeImpact.target_id == g["B"]))
    assert client.patch(f"/api/change-impacts/{imp.id}", json={"status": "DISMISSED"}).status_code == 200
    assert client.patch(f"/api/change-impacts/{w1['id']}", json={"status": "CONFIRMED", "description": "화면 항목 2개 추가"}).status_code == 200
    link = db.scalar(select(TraceabilityLink).where(TraceabilityLink.source_id == g["B"]))
    client.delete(f"/api/links/{link.id}")
    client.delete(f"/api/wbs/{g['W1']}/tasks/{g['T1']}")
    res = client.post(f"/api/change-requests/{c}/analyze").json()
    im = impacts(client, c)
    assert im[("REQUIREMENT", g["B"])]["status"] == "DISMISSED"  # the user's decision is kept
    assert im[("WBS", g["W1"])]["status"] == "CONFIRMED" and im[("TASK", g["T1"])]["status"] == "SUPERSEDED" and res["superseded"] == 1
    assert client.patch(f"/api/change-impacts/{im[('TASK', g['T1'])]['id']}", json={"status": "CONFIRMED"}).status_code == 409


def test_manual_impact_and_permissions(client, db, g):
    pl, kim = g["team"]["pl"], g["team"]["kim"]
    c = cr(client, g["pid"], [])["id"]
    go(client, c, "SUBMITTED")
    assert client.post(f"/api/change-requests/{c}/analyze").status_code == 409  # nothing named yet
    assert kim.post(f"/api/change-requests/{c}/impacts", json={"target_type": "WBS", "target_id": g["W3"]}).status_code == 403
    r = pl.post(f"/api/change-requests/{c}/impacts", json={"target_type": "WBS", "target_id": g["W3"], "impact_kind": "RESCHEDULE"})
    assert r.status_code == 201
    i = impacts(client, c)[("WBS", g["W3"])]
    assert (i["origin"], i["status"], i["confirmed_by"]) == ("USER", "CONFIRMED", "pl")
    assert kim.patch(f"/api/change-impacts/{i['id']}", json={"status": "DISMISSED"}).status_code == 403
    out = user_client(db, "out")
    assert out.get(f"/api/change-requests/{c}").status_code == 404 and out.get("/api/change-requests").json() == []


def test_approval_needs_reviewed_impacts_and_applies_effects(client, db, g):
    pl = g["team"]["pl"]
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}], estimated_days=5)["id"]
    go(client, c, "SUBMITTED")
    go(client, c, "REVIEW")
    client.post(f"/api/change-requests/{c}/analyze")
    r = client.post(f"/api/change-requests/{c}/request-approval")
    assert r.status_code == 409 and "4건" in r.json()["detail"]  # proposals not reviewed yet
    im = impacts(client, c)
    for key, st in (((("WBS", g["W1"])), "CONFIRMED"), ((("WBS", g["W2"])), "CONFIRMED"), ((("REQUIREMENT", g["B"])), "DISMISSED"), ((("TASK", g["T1"])), "DISMISSED")):
        client.patch(f"/api/change-impacts/{im[key]['id']}", json={"status": st})
    sched = client.get(f"/api/change-requests/{c}").json()["schedule"]
    # +5 on W1 and +5 on W2, and W2 also waits for W1 → the project end moves 10 days
    assert sched["available"] and sched["items"] == 2 and sched["shift_days"] == 10
    assert {m["title"] for m in sched["moved"]} == {"조회 화면 개발", "조회 화면 테스트"}  # W2 also moves (it follows W1)
    a = pl.post(f"/api/change-requests/{c}/request-approval").json()["approval_id"]
    assert pl.post(f"/api/approvals/{a}/approve").status_code == 403  # PM only
    assert client.post(f"/api/approvals/{a}/approve", json={"note": "고객 합의 완료"}).status_code == 200
    d = client.get(f"/api/change-requests/{c}").json()
    assert (d["status"], d["decided_by"], d["decision_note"]) == ("APPROVED", "tester", "고객 합의 완료")
    db.expire_all()
    changed = {(x.source_type, x.source_id) for x in db.scalars(select(TraceabilityLink).where(TraceabilityLink.relation_type == "CHANGED_BY",
                                                                                                TraceabilityLink.target_id == c))}
    assert changed == {("REQUIREMENT", g["A"]), ("WBS", g["W1"]), ("WBS", g["W2"])}  # not the dismissed ones
    ra = db.get(Requirement, g["A"])
    assert (ra.status, ra.current_version, ra.change_request_id) == ("REVIEW", 2, c)  # next version opened, NOT approved
    assert db.get(Requirement, g["B"]).status == "DRAFT"
    assert db.get(WbsItem, g["W1"]).planned_end == D + timedelta(days=4)  # the WBS itself is not changed
    todo = {(f["type"], f["id"]) for f in d["follow_ups"]}
    assert todo == {("WBS", g["W1"]), ("WBS", g["W2"]), ("REQUIREMENT", g["A"])}
    assert client.patch(f"/api/change-requests/{c}", json={"title": "x"}).status_code == 409
    assert client.post(f"/api/change-requests/{c}/impacts", json={"target_type": "WBS", "target_id": g["W3"]}).status_code == 409
    assert go(pl, c, "IMPLEMENTED").json()["status"] == "IMPLEMENTED"
    # approving the reopened requirement records which change request it came from
    approve_flow(client, client, g["A"])
    v2 = client.get(f"/api/requirements/{g['A']}").json()["versions"][0]
    assert (v2["version"], v2["change_request_id"]) == (2, c) and "CR-001" in v2["change_reason"]


def test_stale_change_request_approval(client, db, g):
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])["id"]
    go(client, c, "SUBMITTED")
    go(client, c, "REVIEW")
    a = client.post(f"/api/change-requests/{c}/request-approval").json()["approval_id"]
    client.patch(f"/api/change-requests/{c}", json={"after_text": "바뀐 내용"})
    assert client.post(f"/api/approvals/{a}/approve").status_code == 409
    db.expire_all()
    assert db.get(ApprovalRequest, a).status == "STALE" and db.get(Requirement, g["A"]).status == "APPROVED"


def test_schedule_effect_needs_estimate_and_wbs(client, db, g):
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])["id"]
    s = client.get(f"/api/change-requests/{c}").json()["schedule"]
    assert s["available"] is False and "추가 작업 일수" in s["reason"]
    client.patch(f"/api/change-requests/{c}", json={"estimated_days": 3})
    s = client.get(f"/api/change-requests/{c}").json()["schedule"]
    assert s["available"] is False and "WBS" in s["reason"]


def test_global_list_counts(client, db, g):
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["A"]}])["id"]
    go(client, c, "SUBMITTED")
    client.post(f"/api/change-requests/{c}/analyze")
    row = next(x for x in client.get("/api/change-requests").json() if x["id"] == c)
    assert row["impacts"] == {"CONFIRMED": 1, "PROPOSED": 4}
    assert [x["cr_code"] for x in client.get(f"/api/projects/{g['pid']}/change-requests", params={"status": "SUBMITTED"}).json()] == ["CR-001"]
    _ = ActionItem


def test_new_proposals_after_the_request_make_it_stale(client, db, g):
    c = cr(client, g["pid"], [{"type": "REQUIREMENT", "id": g["B"]}])["id"]  # B → (depends on) A: nothing proposed yet from B's side
    go(client, c, "SUBMITTED")
    go(client, c, "REVIEW")
    a = client.post(f"/api/change-requests/{c}/request-approval").json()["approval_id"]
    client.post(f"/api/projects/{g['pid']}/links", json={"source_type": "WBS", "source_id": g["W3"], "relation_type": "IMPLEMENTS",
                                                          "target_type": "REQUIREMENT", "target_id": g["B"]})
    assert client.post(f"/api/change-requests/{c}/analyze").json()["proposed"] >= 1
    assert client.post(f"/api/approvals/{a}/approve").status_code == 409  # unreviewed proposals appeared after the request
    db.expire_all()
    assert db.get(ApprovalRequest, a).status == "STALE"
