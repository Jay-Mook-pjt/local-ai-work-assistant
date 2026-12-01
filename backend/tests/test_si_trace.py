"""SI-C: traceability links — every validation rule, derived (SYSTEM) links, proposals, soft delete and
revival, permissions, dangling links (moved / deleted meetings)."""

from datetime import date

import pytest
from sqlalchemy import select

from app.models import ActionItem, Meeting, Project, ProjectDecision, ProjectIssue, TaskMention, TraceabilityLink
from app.services.si import SIError, trace
from tests.test_continuity_rules import meeting
from tests.test_si_access import uid, user_client


@pytest.fixture
def g(client, db):
    pid = client.post("/api/projects", json={"name": "추적 프로젝트", "project_code": "TRC"}).json()["id"]
    qid = client.post("/api/projects", json={"name": "다른 프로젝트", "project_code": "OTH"}).json()["id"]
    p, q = db.get(Project, pid), db.get(Project, qid)
    m1, (t1, t2) = meeting(db, p, date(2026, 11, 3), "1차", tasks=[("요구사항 정리", "김", "11월 20일", "PENDING", None), ("화면 설계", "이", "미확인", "PENDING", None)])
    m2, (t3,) = meeting(db, p, date(2026, 11, 10), "2차", tasks=[("요구사항 정리", "김", "11월 25일", "IN_PROGRESS", t1.id)])
    mq, (tq,) = meeting(db, q, date(2026, 11, 3), "다른 회의", tasks=[("요구사항 정리", "박", "미확인", "PENDING", None)])
    d1 = ProjectDecision(project_id=pid, meeting_id=m1.id, decision_content="오픈일은 12월 1일로 한다.")
    i1 = ProjectIssue(project_id=pid, meeting_id=m2.id, issue_title="테스트 서버 사양 부족")
    db.add_all([d1, i1, TaskMention(action_item_id=t1.id, project_id=pid, meeting_id=m2.id, kind="CONTINUED")])
    db.commit()
    return {"pid": pid, "qid": qid, "M": [m1, m2], "T": [t1, t2, t3], "D": d1, "I": i1, "MQ": mq, "TQ": tq}


def link(client, pid, s, rel, t, **kw):
    return client.post(f"/api/projects/{pid}/links", json={"source_type": s[0], "source_id": s[1], "relation_type": rel, "target_type": t[0], "target_id": t[1]} | kw)


def T(x):  # noqa: N802
    return ("TASK", x.id)


def test_create_and_read_with_derived_links(client, db, g):
    pid, (t1, t2, t3) = g["pid"], g["T"]
    r = link(client, pid, T(t2), "RELATED_TO", T(t1), note=" 같은 화면 ", evidence_reference={"meeting_id": g["M"][0].id, "timestamp": "00:03:00"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["approval_status"], body["origin"], body["created_by"], body["note"]) == ("CONFIRMED", "USER", "tester", "같은 화면")
    assert (body["source_id"], body["target_id"]) == tuple(sorted([t1.id, t2.id]))  # RELATED_TO stored in canonical order
    of = client.get(f"/api/projects/{pid}/links/of/TASK/{t1.id}").json()
    kinds = sorted((x["relation"], x["other"]["type"], x["other"]["id"], x["origin"]) for x in of["links"])
    assert kinds == sorted([
        ("RELATED_TO", "TASK", t2.id, "USER"),  # stored
        ("DERIVED_FROM", "MEETING", g["M"][0].id, "SYSTEM"),  # its meeting
        ("RELATED_TO", "TASK", t3.id, "SYSTEM"),  # the later task that continues it
        ("DISCUSSED_IN", "MEETING", g["M"][1].id, "SYSTEM"),  # task mention in another meeting
    ])
    assert all(x["editable"] is False for x in of["links"] if x["origin"] == "SYSTEM")
    m1 = client.get(f"/api/projects/{pid}/links/of/MEETING/{g['M'][0].id}").json()
    assert {(x["relation"], x["other"]["type"]) for x in m1["links"]} == {("DERIVED_FROM", "TASK"), ("DERIVED_FROM", "DECISION")}
    assert [x["other"]["label"] for x in client.get(f"/api/projects/{pid}/links/of/ISSUE/{g['I'].id}").json()["links"]] == ["2차"]


@pytest.mark.parametrize(("case", "status", "msg"), [
    ("reverse duplicate", 409, "이미 같은 연결"),
    ("not allowed pair", 422, "만들 수 없습니다"),
    ("self", 422, "같은 대상끼리"),
    ("other project", 422, "같은 프로젝트"),
    ("missing", 404, "찾을 수 없습니다"),
    ("already derived", 409, "기존 기록"),
    ("type not available yet", 422, "아직 연결할 수 없는"),
])
def test_validation_rules(client, db, g, case, status, msg, monkeypatch):
    pid, (t1, t2, _t3) = g["pid"], g["T"]
    if case == "type not available yet":  # every type has a table since SI-I: take one away for this check
        monkeypatch.delitem(trace.RESOLVERS, "TEST_CASE")
    assert link(client, pid, T(t1), "RELATED_TO", T(t2)).status_code == 201
    args = {
        "reverse duplicate": (T(t2), "RELATED_TO", T(t1)),
        "not allowed pair": (("MEETING", g["M"][0].id), "DISCUSSED_IN", ("MEETING", g["M"][1].id)),
        "self": (T(t1), "RELATED_TO", T(t1)),
        "other project": (T(t1), "RELATED_TO", T(g["TQ"])),
        "missing": (T(t1), "RELATED_TO", ("TASK", "0" * 32)),
        "already derived": (T(t1), "DERIVED_FROM", ("MEETING", g["M"][0].id)),
        "type not available yet": (("TEST_CASE", "1" * 32), "DISCUSSED_IN", ("MEETING", g["M"][0].id)),
    }[case]
    r = link(client, pid, *args)
    assert r.status_code == status and msg in r.json()["detail"], r.text
    assert db.query(TraceabilityLink).count() == 1


def test_link_in_another_projects_url_is_refused(client, db, g):
    t1, t2, _ = g["T"]
    r = link(client, g["qid"], T(t1), "RELATED_TO", T(t2))  # both objects belong to TRC, URL says OTH
    assert r.status_code == 422


def test_depends_on_cycle(db, g):
    """DELIVERABLE has no table yet (SI-F); a stand-in resolver checks the generic DEPENDS_ON cycle rule."""
    ids = {c * 32: trace.Obj("DELIVERABLE", c * 32, g["pid"], c) for c in "abc"}
    before = trace.RESOLVERS.get("DELIVERABLE")
    trace.register_type("DELIVERABLE", lambda db_, oid: ids.get(oid))
    try:
        a, b, c = ("DELIVERABLE", "a" * 32), ("DELIVERABLE", "b" * 32), ("DELIVERABLE", "c" * 32)
        kw = {"by": "tester"}
        trace.create_link(db, g["pid"], source_type=a[0], source_id=a[1], relation="DEPENDS_ON", target_type=b[0], target_id=b[1], **kw)
        trace.create_link(db, g["pid"], source_type=b[0], source_id=b[1], relation="DEPENDS_ON", target_type=c[0], target_id=c[1], **kw)
        with pytest.raises(SIError, match="순환"):
            trace.create_link(db, g["pid"], source_type=c[0], source_id=c[1], relation="DEPENDS_ON", target_type=a[0], target_id=a[1], **kw)
        trace.create_link(db, g["pid"], source_type=a[0], source_id=a[1], relation="DEPENDS_ON", target_type=c[0], target_id=c[1], **kw)  # a shortcut is fine
    finally:
        if before is None:
            trace.RESOLVERS.pop("DELIVERABLE")
        else:
            trace.RESOLVERS["DELIVERABLE"] = before


def test_proposals_need_a_decision(client, db, g):
    pid, (t1, t2, _t3) = g["pid"], g["T"]
    p = trace.create_link(db, pid, source_type="TASK", source_id=t1.id, relation="RELATED_TO", target_type="TASK", target_id=t2.id, by="ai", origin="AI",
                          confidence=0.7)
    assert (p.approval_status, p.confidence) == ("PROPOSED", 0.7)
    assert client.get(f"/api/projects/{pid}/links/of/TASK/{t1.id}", params={"include_proposed": False}).json()["proposed"] == 0
    member = user_client(db, "kim")
    client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, "kim"), "project_role": "MEMBER"})
    assert member.post(f"/api/links/{p.id}/decision", json={"approve": True}).status_code == 403
    r = client.post(f"/api/links/{p.id}/decision", json={"approve": False})
    assert r.json()["approval_status"] == "REJECTED" and r.json()["decided_by"] == "tester"
    assert client.post(f"/api/links/{p.id}/decision", json={"approve": True}).status_code == 409
    db.expire_all()  # the API changed the row in its own session
    with pytest.raises(SIError, match="거절한"):
        trace.create_link(db, pid, source_type="TASK", source_id=t1.id, relation="RELATED_TO", target_type="TASK", target_id=t2.id, by="ai", origin="AI")
    again = link(client, pid, T(t1), "RELATED_TO", T(t2))  # the user may still make it themselves
    assert again.status_code == 201 and again.json()["id"] == p.id and again.json()["approval_status"] == "CONFIRMED" and again.json()["confidence"] is None


def test_confirming_a_proposal_whose_object_moved_is_refused(client, db, g):
    pid, (t1, t2, _t3) = g["pid"], g["T"]
    p = trace.create_link(db, pid, source_type="TASK", source_id=t1.id, relation="RELATED_TO", target_type="TASK", target_id=t2.id, by="ai", origin="RULE")
    g["M"][0].project_id = g["qid"]
    db.commit()
    assert client.post(f"/api/links/{p.id}/decision", json={"approve": True}).status_code == 409


def test_delete_is_soft_and_by_creator_or_pl(client, db, g):
    pid, (t1, t2, t3) = g["pid"], g["T"]
    a, b = user_client(db, "kim"), user_client(db, "lee")
    for u in ("kim", "lee"):
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, u), "project_role": "MEMBER"})
    mine = link(a, pid, T(t2), "RELATED_TO", T(t3)).json()
    assert b.delete(f"/api/links/{mine['id']}").status_code == 403  # another member
    assert a.delete(f"/api/links/{mine['id']}").status_code == 204  # its creator
    row = db.get(TraceabilityLink, mine["id"])
    db.refresh(row)
    assert row.deleted_at is not None
    assert a.delete(f"/api/links/{mine['id']}").status_code == 404
    revived = link(b, pid, T(t3), "RELATED_TO", T(t2))
    assert revived.status_code == 201 and revived.json()["id"] == mine["id"] and revived.json()["created_by"] == "lee"
    outsider = user_client(db, "out")
    assert outsider.delete(f"/api/links/{mine['id']}").status_code == 404  # not even told it exists
    assert client.get(f"/api/projects/{pid}/links").json()[0]["id"] == mine["id"]
    _ = t1


def test_moved_meeting_hides_links_and_integrity_reports_them(client, db, g):
    pid, (t1, t2, _t3) = g["pid"], g["T"]
    lk = link(client, pid, T(t1), "RELATED_TO", T(t2)).json()
    dlink = link(client, pid, ("DECISION", g["D"].id), "DISCUSSED_IN", ("MEETING", g["M"][1].id)).json()
    assert client.get(f"/api/projects/{pid}/trace/integrity").json() == {"checked": 2, "problems": []}
    g["M"][1].project_id = g["qid"]  # the user moves meeting 2 to the other project
    db.commit()
    of = client.get(f"/api/projects/{pid}/links/of/DECISION/{g['D'].id}").json()
    assert all(x["other"]["id"] != g["M"][1].id for x in of["links"])
    rep = client.get(f"/api/projects/{pid}/trace/integrity").json()
    assert rep["checked"] == 2 and [(p["link_id"], p["problem"]) for p in rep["problems"]] == [(dlink["id"], "OTHER_PROJECT")]
    assert db.get(TraceabilityLink, dlink["id"]).deleted_at is None  # reported, not removed
    _ = lk


def test_deleting_a_meeting_retires_its_links(client, db, g):
    pid, (t1, t2, t3) = g["pid"], g["T"]
    keep = link(client, pid, T(t1), "RELATED_TO", T(t2)).json()
    gone = link(client, pid, T(t3), "RELATED_TO", T(t2)).json()  # t3 belongs to meeting 2
    to_m = link(client, pid, ("DECISION", g["D"].id), "DISCUSSED_IN", ("MEETING", g["M"][1].id)).json()
    m2_id, t3_id = g["M"][1].id, t3.id
    assert client.delete(f"/api/meetings/{m2_id}").status_code == 204
    db.expire_all()
    assert db.get(Meeting, m2_id) is None and db.get(ActionItem, t3_id) is None
    rows = {r.id: r for r in db.scalars(select(TraceabilityLink))}
    assert rows[keep["id"]].deleted_at is None
    assert rows[gone["id"]].deleted_at is not None and rows[to_m["id"]].deleted_at is not None
    assert "회의 삭제" in rows[gone["id"]].note
    assert client.get(f"/api/projects/{pid}/trace/integrity").json()["problems"] == []


def test_rules_endpoint_lists_types_and_pairs(client):
    body = client.get("/api/trace/rules").json()
    avail = {t["type"] for t in body["types"] if t["available"]}
    assert avail == set(trace.OBJECT_TYPES) and len(body["types"]) == 12  # SI-I: TEST_CASE, TEST_RESULT, DEFECT; role-based workspace PHASE 5: DOCUMENT and len(body["relations"]) == 9
    assert trace.allowed("TEST_CASE", "VALIDATES", "REQUIREMENT") and not trace.allowed("REQUIREMENT", "VALIDATES", "TEST_CASE")
    assert all(trace.allowed(t, "RELATED_TO", u) for t in trace.OBJECT_TYPES for u in trace.OBJECT_TYPES)
