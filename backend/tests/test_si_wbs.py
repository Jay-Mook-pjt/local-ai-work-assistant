"""SI-D: WBS tree, roll-up, delays and forecast, dependencies, move/delete, permissions, meeting-task links,
baseline approval, risk signal, portfolio."""

import time
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import ActionItem, ActionItemHistory, ApprovalRequest, EntityHistory, Project, RiskSignal, WbsDependency, WbsItem
from app.services.si import wbs
from tests.test_continuity_rules import meeting
from tests.test_si_access import uid, user_client

D = date(2026, 12, 1)  # plan start used by most tests


def mk(client, pid, title, **kw):
    body = {"title": title} | {k: (v.isoformat() if isinstance(v, date) else v) for k, v in kw.items()}
    r = client.post(f"/api/projects/{pid}/wbs", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def patch(client, wid, **kw):
    return client.patch(f"/api/wbs/{wid}", json={k: (v.isoformat() if isinstance(v, date) else v) for k, v in kw.items()})


def items(client, pid):
    return {i["title"]: i for i in client.get(f"/api/projects/{pid}/wbs").json()["items"]}


def at(db, pid, today):
    return {i["title"]: i for i in wbs.view(db, pid, today)["items"]}


@pytest.fixture
def pid(client):
    return client.post("/api/projects", json={"name": "WBS 프로젝트", "project_code": "WBS"}).json()["id"]


def test_tree_codes_and_rollup(client, db, pid):
    a = mk(client, pid, "분석")
    mk(client, pid, "요구 정의", parent_id=a, planned_start=D, planned_end=D + timedelta(days=4), progress=50, status="IN_PROGRESS")  # 5 days
    mk(client, pid, "화면 설계", parent_id=a, planned_start=D + timedelta(days=5), planned_end=D + timedelta(days=14), progress=20, status="IN_PROGRESS")  # 10 days
    mk(client, pid, "분석 완료", parent_id=a, kind="MILESTONE", planned_end=D + timedelta(days=14))
    mk(client, pid, "개발", planned_start=D + timedelta(days=15), planned_end=D + timedelta(days=30))
    it = items(client, pid)
    assert [(i["code"], i["title"], i["depth"]) for i in client.get(f"/api/projects/{pid}/wbs").json()["items"]] == [
        ("1", "분석", 0), ("1.1", "요구 정의", 1), ("1.2", "화면 설계", 1), ("1.3", "분석 완료", 1), ("2", "개발", 0)]
    s = it["분석"]
    assert s["is_summary"] and s["progress"] == 30.0  # (5×50 + 10×20) / 15; the milestone does not count
    assert (s["planned_start"], s["planned_end"], s["status"], s["effective_weight"]) == (D.isoformat(), (D + timedelta(days=14)).isoformat(), "IN_PROGRESS", 15)
    assert it["분석 완료"]["planned_start"] == it["분석 완료"]["planned_end"]  # a milestone is one day
    body = client.get(f"/api/projects/{pid}/wbs").json()["summary"]
    assert body["progress"] == round((5 * 50 + 10 * 20 + 16 * 0) / 31, 1) and body["tasks"] == 3 and body["milestones"] == 1


def test_weight_cancelled_done_and_status_rollup(client, db, pid):
    a = mk(client, pid, "요약")
    x = mk(client, pid, "X", parent_id=a, planned_start=D, planned_end=D + timedelta(days=9), weight=1)
    y = mk(client, pid, "Y", parent_id=a, planned_start=D, planned_end=D + timedelta(days=9), weight=3)
    z = mk(client, pid, "Z", parent_id=a, planned_start=D, planned_end=D + timedelta(days=99))
    patch(client, x, status="DONE")
    patch(client, z, status="CANCELLED")
    it = items(client, pid)
    assert it["X"]["progress"] == 100 and it["요약"]["progress"] == 25.0  # (1×100 + 3×0) / 4; cancelled Z ignored
    assert it["요약"]["planned_end"] == (D + timedelta(days=9)).isoformat()  # Z's end is not used
    assert it["Z"]["effective_weight"] == 0 and it["Y"]["effective_weight"] == 3
    db.expire_all()
    assert db.get(WbsItem, x).progress == 100  # DONE stores 100, not only shows it
    patch(client, y, status="DONE")
    assert items(client, pid)["요약"]["status"] == "DONE"


def test_invalid_edits(client, db, pid):
    a = mk(client, pid, "요약")
    c = mk(client, pid, "작업", parent_id=a)
    m = mk(client, pid, "검수", kind="MILESTONE", planned_end=D)
    for body in ({"progress": 10}, {"status": "DONE"}, {"planned_end": "2026-12-31"}, {"kind": "MILESTONE"}):
        r = patch(client, a, **body)
        assert r.status_code == 422, (body, r.text)
    assert patch(client, c, planned_start=D, planned_end=D - timedelta(days=1)).status_code == 422
    assert patch(client, c, title="  ").status_code == 422
    assert patch(client, c, progress=101).status_code == 422
    assert client.post(f"/api/projects/{pid}/wbs", json={"title": "x", "parent_id": m}).status_code == 422  # nothing under a milestone
    assert client.post(f"/api/projects/{pid}/wbs", json={"title": "x", "assignee_user_id": "0" * 32}).status_code == 422  # not a member
    r = patch(client, c, status="DONE")
    assert r.status_code == 200 and items(client, pid)["작업"]["progress"] == 100


def test_delays_and_forecast(client, db, pid):
    p = db.get(Project, pid)
    p.end_date = D + timedelta(days=20)
    db.commit()
    t = D + timedelta(days=10)  # "today"
    over = mk(client, pid, "지난 작업", planned_start=D, planned_end=D + timedelta(days=4), progress=60, status="IN_PROGRESS")  # ended day 4
    behind = mk(client, pid, "느린 작업", planned_start=D + timedelta(days=5), planned_end=D + timedelta(days=14), progress=10, status="IN_PROGRESS")
    late = mk(client, pid, "늦은 시작", planned_start=D + timedelta(days=8), planned_end=D + timedelta(days=12))
    nxt = mk(client, pid, "후속 작업", planned_start=D + timedelta(days=11), planned_end=D + timedelta(days=15))  # FS after 지난 작업
    ff = mk(client, pid, "마무리", planned_start=D + timedelta(days=12), planned_end=D + timedelta(days=13))
    ok = mk(client, pid, "완료 작업", planned_start=D, planned_end=D + timedelta(days=2), status="DONE")
    hold = mk(client, pid, "보류 작업", planned_start=D + timedelta(days=9), planned_end=D + timedelta(days=30), status="ON_HOLD")
    for a, b, typ, lag in ((over, nxt, "FS", 2), (behind, ff, "FF", 0)):
        assert client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": a, "successor_id": b, "type": typ, "lag_days": lag}).status_code == 201
    v = at(db, pid, t)
    assert v["지난 작업"]["delay"] == {"kind": "OVERDUE", "days": 6, "label": "계획 종료일 6일 지남"}
    assert v["느린 작업"]["delay"]["kind"] == "BEHIND" and v["느린 작업"]["delay"]["gap"] == 50  # 6 of 10 days → 60% expected, 10% done
    assert v["늦은 시작"]["delay"] == {"kind": "LATE_START", "days": 2, "label": "시작 예정일 2일 지남"}
    # 지난 작업 cannot end before today (day 10) → 후속 may start day 10+1+2 = 13 instead of 11
    assert v["후속 작업"]["delay"]["kind"] == "CHAIN" and v["후속 작업"]["delay"]["days"] == 2 and v["후속 작업"]["delay"]["by"] == over
    assert v["후속 작업"]["expected_start"] == (D + timedelta(days=13)).isoformat() and v["후속 작업"]["expected_end"] == (D + timedelta(days=17)).isoformat()
    assert v["후속 작업"]["forecast_slip_days"] == 2
    # 느린 작업 keeps its planned end (day 14) → FF: 마무리 must end ≥ day 14, planned day 13
    assert v["마무리"]["delay"]["kind"] == "CHAIN" and v["마무리"]["expected_end"] == (D + timedelta(days=14)).isoformat()
    assert v["완료 작업"]["delay"] is None and v["보류 작업"]["delay"] is None
    s = wbs.view(db, pid, t)["summary"]
    assert (s["overdue"], s["behind"], s["late_start"], s["chain"]) == (1, 1, 1, 2)
    assert s["expected_end"] == (D + timedelta(days=30)).isoformat() and s["project_slip_days"] == 10  # the on-hold item ends day 30
    _ = ok, hold


def test_late_start_keeps_duration_and_pushes_chain(client, db, pid):
    a = mk(client, pid, "A", planned_start=D, planned_end=D + timedelta(days=4))  # 5 days, not started
    b = mk(client, pid, "B", planned_start=D + timedelta(days=5), planned_end=D + timedelta(days=6))
    client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": a, "successor_id": b})
    v = at(db, pid, D + timedelta(days=2))
    assert v["A"]["expected_start"] == (D + timedelta(days=2)).isoformat() and v["A"]["expected_end"] == (D + timedelta(days=6)).isoformat()
    assert v["B"]["expected_start"] == (D + timedelta(days=7)).isoformat() and v["B"]["delay"]["kind"] == "CHAIN"


def test_dependency_rules(client, db, pid):
    a, b, c = (mk(client, pid, n) for n in "ABC")
    parent = mk(client, pid, "P")
    mk(client, pid, "P1", parent_id=parent)
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    x = mk(client, other, "X")
    post = lambda p, s, **kw: client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": p, "successor_id": s} | kw)  # noqa: E731
    assert post(a, b).status_code == 201 and post(b, c).status_code == 201
    assert post(a, b).status_code == 409
    assert post(c, a).status_code == 422 and "순환" in post(c, a).json()["detail"]
    assert post(a, a).status_code == 422
    assert post(a, x).status_code == 422
    assert post(a, parent).status_code == 422  # not on a summary
    assert post(a, c, lag_days=400).status_code == 422
    assert post(a, c, type="XX").status_code == 422
    r = client.post(f"/api/projects/{pid}/wbs", json={"title": "B 하위", "parent_id": b})
    assert r.status_code == 409  # B has dependencies → it cannot become a summary
    dep = db.scalar(select(WbsDependency).where(WbsDependency.predecessor_id == a, WbsDependency.successor_id == b))
    assert client.delete(f"/api/wbs-dependencies/{dep.id}").status_code == 204
    assert post(c, a).status_code == 201  # no cycle any more (a→b removed: c→a, b→c)
    again = post(a, b)
    assert again.status_code == 422  # a→b→c→a would be a cycle
    client.delete(f"/api/wbs-dependencies/{db.scalar(select(WbsDependency.id).where(WbsDependency.predecessor_id == c))}")
    again = post(a, b, type="SS", lag_days=-1)
    assert again.status_code == 201 and again.json()["id"] == dep.id  # the same row revived
    deps = client.get(f"/api/projects/{pid}/wbs").json()["dependencies"]
    assert {(d["predecessor_id"], d["successor_id"], d["type"], d["lag_days"]) for d in deps} == {(a, b, "SS", -1), (b, c, "FS", 0)}


def test_move_and_delete(client, db, pid):
    a, b = mk(client, pid, "A"), mk(client, pid, "B")
    a1 = mk(client, pid, "A1", parent_id=a)
    mk(client, pid, "A2", parent_id=a)
    assert client.post(f"/api/wbs/{a}/move", json={"parent_id": a1}).status_code == 422  # under its own child
    assert client.post(f"/api/wbs/{a}/move", json={"parent_id": a}).status_code == 422
    assert client.post(f"/api/wbs/{b}/move", json={"parent_id": None, "position": 0}).status_code == 200
    assert client.post(f"/api/wbs/{a1}/move", json={"parent_id": b}).status_code == 200
    codes = {i["title"]: i["code"] for i in client.get(f"/api/projects/{pid}/wbs").json()["items"]}
    assert codes == {"B": "1", "A1": "1.1", "A": "2", "A2": "2.1"}
    assert any(h.field == "parent_id" and h.new_value == b for h in db.scalars(select(EntityHistory).where(EntityHistory.target_id == a1)))
    assert client.delete(f"/api/wbs/{b}").status_code == 409  # has a child
    m = meeting(db, db.get(Project, pid), D, "회의", tasks=[("요구사항 정리", "김", "미확인", "PENDING", None)])[1][0]
    db.commit()
    c = mk(client, pid, "C")
    assert client.post(f"/api/wbs/{a1}/tasks/{m.id}").status_code == 201
    client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": a1, "successor_id": c})
    assert client.delete(f"/api/wbs/{a1}").status_code == 204
    db.expire_all()
    assert db.get(WbsItem, a1).deleted_at is not None and db.get(ActionItem, m.id).wbs_item_id is None
    assert db.scalar(select(ActionItemHistory).where(ActionItemHistory.action_item_id == m.id, ActionItemHistory.new_value.is_(None))).source == "WBS"
    assert client.get(f"/api/projects/{pid}/wbs").json()["dependencies"] == []
    assert client.patch(f"/api/wbs/{a1}", json={"title": "x"}).status_code == 404


def test_permissions(client, db, pid):
    kim, lee, pl = user_client(db, "kim"), user_client(db, "lee"), user_client(db, "pl")
    for u, role in (("kim", "MEMBER"), ("lee", "MEMBER"), ("pl", "PL")):
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, u), "project_role": role})
    mine = mk(client, pid, "김 작업", assignee_user_id=uid(db, "kim"), planned_start=D, planned_end=D + timedelta(days=3))
    other = mk(client, pid, "이 작업", assignee_user_id=uid(db, "lee"))
    assert kim.post(f"/api/projects/{pid}/wbs", json={"title": "x"}).status_code == 403
    assert patch(kim, mine, progress=40, status="IN_PROGRESS", actual_start=D).status_code == 200
    assert patch(kim, mine, title="바꿈").status_code == 403  # not their field
    assert patch(kim, mine, planned_end=D + timedelta(days=9)).status_code == 403
    assert patch(kim, other, progress=10).status_code == 403  # not their item
    assert patch(pl, other, title="PL이 바꿈", planned_start=D).status_code == 200
    assert pl.post(f"/api/projects/{pid}/wbs", json={"title": "PL 작업"}).status_code == 201
    out = user_client(db, "out")
    assert out.get(f"/api/projects/{pid}/wbs").status_code == 404
    assert patch(out, mine, progress=1).status_code == 404 and out.get(f"/api/wbs/{mine}/history").status_code == 404
    assert items(client, pid)["김 작업"]["progress"] == 40 and items(client, pid)["김 작업"]["assignee"] == "kim"


def test_meeting_task_links_and_trace(client, db, pid):
    p = db.get(Project, pid)
    other = Project(project_code="Q", name="다른")
    db.add(other)
    db.flush()
    _, (t1,) = meeting(db, p, D, "1차", tasks=[("화면 설계 검토", "김", "미확인", "PENDING", None)])
    _, (tq,) = meeting(db, other, D, "다른 회의", tasks=[("화면 설계 검토", "박", "미확인", "PENDING", None)])
    db.commit()
    a = mk(client, pid, "요약")
    leaf = mk(client, pid, "화면 설계", parent_id=a)
    nxt = mk(client, pid, "개발")
    client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": leaf, "successor_id": nxt})
    assert client.post(f"/api/wbs/{leaf}/tasks/{tq.id}").status_code == 422  # another project's task
    assert client.post(f"/api/wbs/{a}/tasks/{t1.id}").status_code == 422  # summary
    assert client.post(f"/api/wbs/{leaf}/tasks/{t1.id}").status_code == 201
    assert client.post(f"/api/wbs/{leaf}/tasks/{t1.id}").status_code == 409
    assert [x["id"] for x in client.get(f"/api/wbs/{leaf}/tasks").json()] == [t1.id] and items(client, pid)["화면 설계"]["task_count"] == 1
    of = client.get(f"/api/projects/{pid}/links/of/WBS/{leaf}").json()
    assert {(x["relation"], x["other"]["type"], x["origin"]) for x in of["links"]} == {("IMPLEMENTS", "TASK", "SYSTEM"), ("DEPENDS_ON", "WBS", "SYSTEM")}
    task_side = client.get(f"/api/projects/{pid}/links/of/TASK/{t1.id}").json()
    assert ("IMPLEMENTS", "WBS") in {(x["relation"], x["other"]["type"]) for x in task_side["links"]}
    r = client.post(f"/api/projects/{pid}/links", json={"source_type": "TASK", "source_id": t1.id, "relation_type": "IMPLEMENTS", "target_type": "WBS", "target_id": nxt})
    assert r.status_code == 422 and "WBS 화면" in r.json()["detail"]
    r = client.post(f"/api/projects/{pid}/links", json={"source_type": "WBS", "source_id": nxt, "relation_type": "DISCUSSED_IN", "target_type": "MEETING",
                                                         "target_id": t1.meeting_id})
    assert r.status_code == 201  # other relations to a WBS item are stored as usual
    assert client.delete(f"/api/wbs/{leaf}/tasks/{t1.id}").status_code == 204
    db.expire_all()
    assert db.get(ActionItem, t1.id).wbs_item_id is None


def test_baseline_first_set_then_change_by_approval(client, db, pid):
    pl = user_client(db, "pl")
    client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, "pl"), "project_role": "PL"})
    a = mk(client, pid, "A", planned_start=D, planned_end=D + timedelta(days=4))
    mk(client, pid, "B", planned_start=D + timedelta(days=5), planned_end=D + timedelta(days=9))
    assert pl.post(f"/api/projects/{pid}/wbs/baseline").status_code == 403  # the first baseline is the PM's
    r = client.post(f"/api/projects/{pid}/wbs/baseline")
    assert r.json() == {"mode": "SET", "count": 2}
    assert items(client, pid)["A"]["baseline_end"] == (D + timedelta(days=4)).isoformat() and items(client, pid)["A"]["baseline_variance_days"] == 0
    assert client.post(f"/api/projects/{pid}/wbs/baseline").status_code == 409  # nothing differs
    patch(client, a, planned_end=D + timedelta(days=6))
    assert items(client, pid)["A"]["baseline_variance_days"] == 2
    req = pl.post(f"/api/projects/{pid}/wbs/baseline").json()
    assert req["mode"] == "REQUESTED" and req["count"] == 1
    assert items(client, pid)["A"]["baseline_end"] == (D + timedelta(days=4)).isoformat()  # unchanged until approved
    assert client.get(f"/api/projects/{pid}/wbs").json()["summary"]["pending_baseline"]["count"] == 1
    assert pl.post(f"/api/projects/{pid}/wbs/baseline").status_code == 409  # one pending request at a time
    assert pl.post(f"/api/approvals/{req['approval_id']}/approve").status_code == 403  # PL may request, not approve
    assert client.post(f"/api/approvals/{req['approval_id']}/approve", json={"edits": {"x": 1}}).status_code == 422
    r = client.post(f"/api/approvals/{req['approval_id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    assert items(client, pid)["A"]["baseline_end"] == (D + timedelta(days=6)).isoformat()
    h = db.scalar(select(EntityHistory).where(EntityHistory.target_id == a, EntityHistory.field == "baseline_end", EntityHistory.source == "APPROVAL"))
    assert h.changed_by == "pl" and h.new_value == (D + timedelta(days=6)).isoformat()
    out = user_client(db, "out")
    assert out.get("/api/approvals").json() == []  # requests of a project the user cannot see


def test_baseline_request_goes_stale_when_the_plan_changes(client, db, pid):
    a = mk(client, pid, "A", planned_start=D, planned_end=D + timedelta(days=4))
    client.post(f"/api/projects/{pid}/wbs/baseline")
    patch(client, a, planned_end=D + timedelta(days=6))
    req = client.post(f"/api/projects/{pid}/wbs/baseline").json()
    patch(client, a, planned_end=D + timedelta(days=8))  # changed again after the request
    r = client.post(f"/api/approvals/{req['approval_id']}/approve")
    assert r.status_code == 409
    db.expire_all()
    assert db.get(ApprovalRequest, req["approval_id"]).status == "STALE" and db.get(WbsItem, a).baseline_end == D + timedelta(days=4)


def test_schedule_delay_risk_signal(client, db, pid):
    today = date.today()
    a = mk(client, pid, "늦은 작업", planned_start=today - timedelta(days=20), planned_end=today - timedelta(days=8), progress=30, status="IN_PROGRESS")
    mk(client, pid, "조금 늦은 작업", planned_start=today - timedelta(days=5), planned_end=today - timedelta(days=1))
    mk(client, pid, "괜찮은 작업", planned_start=today, planned_end=today + timedelta(days=5))
    body = client.get(f"/api/projects/{pid}/risks").json()
    sig = {s["subject"]: s for s in body["signals"] if s["signal_type"] == "SCHEDULE_DELAY"}
    assert set(sig) == {"늦은 작업", "조금 늦은 작업"}
    assert (sig["늦은 작업"]["level"], sig["늦은 작업"]["value"], sig["조금 늦은 작업"]["level"]) == ("MEDIUM", 8, "LOW")
    assert sig["늦은 작업"]["link"] == f"/projects/{pid}?tab=wbs"
    assert body["overall"]["level"] == "MEDIUM" and "회의가 2회 이상" in body["overall"]["reason"]  # judged without meetings
    patch(client, a, status="DONE")  # the WBS changed → the cached result is not reused
    after = client.get(f"/api/projects/{pid}/risks").json()
    assert {s["subject"] for s in after["signals"] if s["signal_type"] == "SCHEDULE_DELAY"} == {"조금 늦은 작업"}
    db.expire_all()
    assert db.scalar(select(RiskSignal.status).where(RiskSignal.target_ref == a)) == "GONE"
    values = client.get("/api/settings/risk").json()["values"]
    values["SCHEDULE_DELAY"]["enabled"] = False
    assert client.put("/api/settings/risk", json=values).status_code == 200
    assert not [s for s in client.get(f"/api/projects/{pid}/risks").json()["signals"] if s["signal_type"] == "SCHEDULE_DELAY"]


def test_portfolio_shows_wbs(client, db, pid):
    today = date.today()
    mk(client, pid, "A", planned_start=today - timedelta(days=9), planned_end=today - timedelta(days=1), progress=50, status="IN_PROGRESS")
    row = next(r for r in client.get("/api/portfolio").json()["projects"] if r["id"] == pid)
    assert row["wbs"]["overdue"] == 1 and row["wbs"]["progress"] == 50.0 and row["wbs"]["baseline_set"] is False


def test_three_hundred_items_are_fast(client, db, pid):
    parents = []
    for i in range(30):
        p = WbsItem(project_id=pid, title=f"단계 {i}", seq=i + 1)
        db.add(p)
        parents.append(p)
    db.flush()
    leaves = []
    for i, p in enumerate(parents):
        for j in range(9):
            s = D + timedelta(days=i * 3 + j)
            leaf = WbsItem(project_id=pid, parent_id=p.id, title=f"작업 {i}-{j}", seq=j + 1, planned_start=s, planned_end=s + timedelta(days=4), progress=j * 10)
            db.add(leaf)
            leaves.append(leaf)
    db.flush()
    for x, y in zip(leaves, leaves[1:], strict=False):
        db.add(WbsDependency(project_id=pid, predecessor_id=x.id, successor_id=y.id))
    db.commit()
    t0 = time.perf_counter()
    body = client.get(f"/api/projects/{pid}/wbs").json()
    elapsed = time.perf_counter() - t0
    assert len(body["items"]) == 300 and len(body["dependencies"]) == 269
    assert elapsed < 2.0, elapsed


def test_project_with_wbs_can_still_be_deleted(client, db, pid):
    a = mk(client, pid, "A")
    for i in range(3):
        mk(client, pid, f"A{i}", parent_id=a)
    b, c = mk(client, pid, "B"), mk(client, pid, "C")
    client.post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": b, "successor_id": c})
    r = client.delete(f"/api/projects/{pid}", params={"confirm_code": "WBS"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.scalar(select(WbsItem.id).where(WbsItem.project_id == pid)) is None and db.scalar(select(WbsDependency.id)) is None


def test_delay_boundaries(client, db, pid):
    mk(client, pid, "오늘 종료", planned_start=D, planned_end=D + timedelta(days=4), progress=90, status="IN_PROGRESS")
    mk(client, pid, "딱 20 부족", planned_start=D, planned_end=D + timedelta(days=9), progress=30, status="IN_PROGRESS")
    mk(client, pid, "19 부족", planned_start=D, planned_end=D + timedelta(days=9), progress=31, status="IN_PROGRESS")
    v = at(db, pid, D + timedelta(days=4))  # 5th of 10 days → 50% expected
    assert v["오늘 종료"]["delay"] is None  # the planned end day itself is not late
    assert v["딱 20 부족"]["delay"]["kind"] == "BEHIND" and v["딱 20 부족"]["delay"]["gap"] == 20
    assert v["19 부족"]["delay"] is None
    assert at(db, pid, D + timedelta(days=5))["오늘 종료"]["delay"]["days"] == 1
