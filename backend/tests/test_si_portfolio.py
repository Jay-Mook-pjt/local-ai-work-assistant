"""SI-C: portfolio — every figure equals the project's intelligence tab, visibility follows membership,
archived/closed handling and the summary totals."""

from datetime import timedelta

from app.models import Project, ProjectMember
from tests.test_risk import D0, T, data  # noqa: F401 - same scenario as PI-7/PI-8
from tests.test_si_access import uid, user_client


def row(body, pid):
    return next(r for r in body["projects"] if r["id"] == pid)


def test_figures_match_the_intelligence_tab(client, db, data):  # noqa: F811
    p = data["P"]
    p.start_date, p.end_date = D0, D0 + timedelta(days=46)
    data["U"].due_date = T - timedelta(days=2)  # overdue
    db.commit()
    body = client.get("/api/portfolio").json()
    r = row(body, p.id)
    intel = client.get(f"/api/projects/{p.id}/intelligence").json()
    assert r["completion_rate"] == intel["progress"]["completion_rate"] and r["period"] == intel["progress"]["period"]
    assert r["tasks"] == {k: intel["tasks"][k] for k in ("total", "open", "overdue", "unassigned_open")} and r["tasks"]["overdue"] == 1
    assert r["risk"]["overall"] == intel["risk"]["overall"] and r["risk"]["open"] == intel["risk"]["open"]
    assert [x["id"] for x in r["risk"]["top"]] == [x["id"] for x in intel["risk"]["top"][:3]]
    assert r["meetings_held"] == 3 and r["latest_meeting"]["id"] == data["M"][2].id and r["next_meeting"]["id"] == data["FUT"].id
    assert r["issues"]["repeated_unresolved"] == 1 == intel["repeated_issues"]["total"]
    from app.intelligence import engine

    snap, _ = engine.snapshot(db, p.id)
    assert r["issues"]["open"] == sum(1 for i in snap["issues"] if i["status"] != "RESOLVED") > 0
    q = row(body, data["Q"].id)
    assert q["meetings_held"] == 1 and q["risk"]["overall"]["level"] == "UNDETERMINED"
    s = body["summary"]
    assert s["projects"] == 2 and s["active"] == 2 and s["overdue_tasks"] == 1 and s["open_tasks"] == r["tasks"]["open"] + q["tasks"]["open"]
    assert body["projects"][0]["id"] == p.id  # riskier project first


def test_leaders_phase_and_behind_schedule(client, db, data):  # noqa: F811
    p = data["P"]
    user_client(db, "kim")
    db.add_all([ProjectMember(project_id=p.id, user_id=uid(db, "tester"), project_role="PM"),
                ProjectMember(project_id=p.id, user_id=uid(db, "kim"), project_role="PL")])
    p.start_date, p.end_date = D0, D0 + timedelta(days=25)  # 23 of 25 days elapsed (92%)
    db.commit()
    client.post(f"/api/projects/{p.id}/phases/template")
    ph = client.get(f"/api/projects/{p.id}/phases").json()["phases"]
    client.patch(f"/api/projects/{p.id}/phases/{ph[0]['id']}", json={"status": "DONE"})
    client.patch(f"/api/projects/{p.id}/phases/{ph[1]['id']}", json={"status": "IN_PROGRESS"})
    r = row(client.get("/api/portfolio").json(), p.id)
    assert (r["pm"], r["pl"], r["member_count"]) == (["tester"], ["kim"], 2)
    assert r["phase"] == {"current": "분석", "total": 7, "done": 1}
    assert r["completion_rate"] == 0 and r["behind_schedule"] is True


def test_visibility_archived_and_closed(client, db, data):  # noqa: F811
    p, q = data["P"], data["Q"]
    kim = user_client(db, "kim")
    assert kim.get("/api/portfolio").json()["projects"] == []
    db.add(ProjectMember(project_id=q.id, user_id=uid(db, "kim"), project_role="MEMBER"))
    db.commit()
    assert [x["id"] for x in kim.get("/api/portfolio").json()["projects"]] == [q.id]
    client.post(f"/api/projects/{p.id}/close", json={"note": "완료"})
    body = client.get("/api/portfolio").json()
    assert body["projects"][-1]["id"] == p.id and body["summary"]["completed"] == 1 and body["summary"]["active"] == 1
    db.get(Project, q.id).status = "ARCHIVED"
    db.commit()
    assert [x["id"] for x in client.get("/api/portfolio").json()["projects"]] == [p.id]
    assert len(client.get("/api/portfolio", params={"include_archived": True}).json()["projects"]) == 2


def test_portfolio_does_not_change_records(client, db, data):  # noqa: F811
    from sqlalchemy import select

    from app.models import ActionItem, AuditLog

    before = [(a.id, a.status, a.due_date, a.assignee) for a in db.scalars(select(ActionItem).order_by(ActionItem.id))]
    client.get("/api/portfolio")
    db.expire_all()
    assert [(a.id, a.status, a.due_date, a.assignee) for a in db.scalars(select(ActionItem).order_by(ActionItem.id))] == before
    assert not db.scalar(select(AuditLog).where(AuditLog.action.like("%PORTFOLIO%")))
