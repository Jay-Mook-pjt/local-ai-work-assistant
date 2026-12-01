"""Role-based workspace PHASE 4: meeting tasks linked to accounts (decision D2), My Tasks (GET /api/workspace/my-work)
and My Schedule (GET /api/workspace/my-schedule)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import ActionItem, ActionItemHistory, Defect, Meeting, TestRun, User, WbsItem
from tests.test_si_access import uid, user_client

TODAY = date.today()


@pytest.fixture
def w(client, db):
    """A: dev (DEVELOPER, 홍개발), pl (PL), twin1/twin2 (both display name 김동명). B: only the admin."""
    ids = {k: client.post("/api/projects", json={"name": f"{k} 내업무", "project_code": f"MW{k}", "end_date": (TODAY + timedelta(days=5)).isoformat()}).json()["id"]
           for k in "AB"}
    cs = {n: user_client(db, n) for n in ("dev", "pl", "twin1", "twin2")}
    for n, dn in (("dev", "홍개발"), ("twin1", "김동명"), ("twin2", "김동명")):
        db.get(User, uid(db, n)).display_name = dn
    db.commit()
    A, B = ids["A"], ids["B"]
    for n, role in (("dev", "DEVELOPER"), ("pl", "PL"), ("twin1", "MEMBER"), ("twin2", "MEMBER")):
        assert client.post(f"/api/projects/{A}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    m = Meeting(title="A 회의", meeting_date=TODAY, project_id=A, created_by="pl")
    mb = Meeting(title="B 회의", meeting_date=TODAY, project_id=B, created_by="admin")
    mf = Meeting(title="다음 주 점검 회의", meeting_date=TODAY + timedelta(days=3), project_id=A, created_by="pl")
    mn = Meeting(title="프로젝트 없는 회의", meeting_date=TODAY, created_by="pl")
    db.add_all([m, mb, mf, mn])
    db.flush()

    def task(meeting, text, assignee, **kw):
        t = ActionItem(meeting_id=meeting.id, project_id=meeting.project_id, task=text, assignee=assignee, deadline="", status=kw.pop("status", "PENDING"),
                       evidence="", timestamp="", **kw)
        db.add(t)
        db.flush()
        return t.id

    t = {
        "byname": task(m, "이름으로 맞는 일", "홍개발", due_date=TODAY + timedelta(days=1)),
        "spaced": task(m, "띄어쓰기 다른 이름", " 홍개발 "),
        "twin": task(m, "동명이인의 일", "김동명"),
        "stranger": task(m, "구성원 아닌 사람의 일", "박외부"),
        "other": task(mb, "B 프로젝트 일", "홍개발"),
        "noproj": task(mn, "프로젝트 없는 일", "홍개발"),
        "done": task(m, "끝난 일", "홍개발", status="COMPLETED"),
    }
    dev = uid(db, "dev")
    wb = WbsItem(project_id=A, title="결제 API", assignee_user_id=dev, planned_start=TODAY - timedelta(days=3), planned_end=TODAY - timedelta(days=1), status="IN_PROGRESS",
                 progress=30)
    ms = WbsItem(project_id=A, title="통합 테스트 착수", kind="MILESTONE", planned_end=TODAY + timedelta(days=4))
    df = Defect(project_id=A, df_no=1, df_code="DF-001", title="PDF 깨짐", status="IN_PROGRESS", assignee_user_id=dev, created_by="pl")
    run = TestRun(project_id=A, name="개발자 단위 테스트", status="PLANNED", owner_user_id=dev, planned_end=TODAY + timedelta(days=2), created_by="pl")
    db.add_all([wb, ms, df, run])
    db.commit()
    return {**ids, **cs, "t": t, "wbs": wb.id, "defect": df.id, "run": run.id}


def _tasks_by_id(c, **params):
    return {t["id"]: t for t in c.get("/api/tasks", params={"status": "ALL", **params}).json()}


# ---- account link (D2) ------------------------------------------------------------------------------------------------------


def test_name_links_only_to_exactly_one_member(client, db, w):
    ts = _tasks_by_id(client)
    dev = uid(db, "dev")
    assert (ts[w["t"]["byname"]]["assignee_user_id"], ts[w["t"]["byname"]]["assignee_link"], ts[w["t"]["byname"]]["assignee_account"]) == (dev, "NAME", "홍개발")
    assert ts[w["t"]["spaced"]]["assignee_link"] == "NAME"  # spaces do not matter
    assert ts[w["t"]["twin"]]["assignee_user_id"] is None  # two members are called 김동명
    assert ts[w["t"]["stranger"]]["assignee_user_id"] is None
    assert ts[w["t"]["other"]]["assignee_user_id"] is None and ts[w["t"]["noproj"]]["assignee_user_id"] is None  # dev is not in B / no project
    # nothing was written to the database by the matching
    assert db.scalar(select(ActionItem.assignee_user_id).where(ActionItem.id == w["t"]["byname"])) is None


def test_pl_links_an_account_and_it_wins_over_the_name(client, db, w):
    twin1 = uid(db, "twin1")
    r = w["pl"].patch(f"/api/tasks/{w['t']['twin']}", json={"assignee_user_id": twin1})
    assert r.status_code == 200, r.text
    assert (r.json()["assignee_user_id"], r.json()["assignee_link"]) == (twin1, "ACCOUNT")
    h = db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id == w["t"]["twin"], ActionItemHistory.field == "assignee_user_id")).all()
    assert [x.new_value for x in h] == [twin1] and h[0].changed_by == "pl"
    # linking byname to twin1 takes it away from dev, also for editing
    assert w["pl"].patch(f"/api/tasks/{w['t']['byname']}", json={"assignee_user_id": twin1}).status_code == 200
    assert w["dev"].patch(f"/api/tasks/{w['t']['byname']}", json={"status": "IN_PROGRESS"}).status_code == 403
    assert w["twin1"].patch(f"/api/tasks/{w['t']['byname']}", json={"status": "IN_PROGRESS"}).status_code == 200
    # clearing the link falls back to the name rule
    r = w["pl"].patch(f"/api/tasks/{w['t']['byname']}", json={"clear": ["assignee_user_id"]})
    assert (r.json()["assignee_user_id"], r.json()["assignee_link"]) == (uid(db, "dev"), "NAME")


def test_link_rules_are_checked(client, db, w):
    assert w["dev"].patch(f"/api/tasks/{w['t']['byname']}", json={"assignee_user_id": uid(db, "dev")}).status_code == 403  # the assignee may not
    assert w["dev"].patch(f"/api/tasks/{w['t']['byname']}", json={"status": "IN_PROGRESS"}).status_code == 200  # but still works on it
    out = user_client(db, "outsider")  # noqa: F841 - creates the account
    r = w["pl"].patch(f"/api/tasks/{w['t']['twin']}", json={"assignee_user_id": uid(db, "outsider")})
    assert r.status_code == 422 and "구성원" in r.json()["detail"]
    r = client.patch(f"/api/tasks/{w['t']['noproj']}", json={"assignee_user_id": uid(db, "dev")})
    assert r.status_code == 422 and "프로젝트가 없는" in r.json()["detail"]
    assert w["pl"].patch(f"/api/tasks/{w['t']['twin']}", json={"assignee_user_id": "x" * 32}).status_code == 422  # not an id


# ---- My Tasks ---------------------------------------------------------------------------------------------------------------


def test_my_work_lists_every_kind_with_columns_and_moves(w):
    d = w["dev"].get("/api/workspace/my-work").json()
    by = {(i["kind"], i["title"]) for i in d["items"]}
    assert by == {("WBS", "결제 API"), ("DEFECT", "DF-001 PDF 깨짐"), ("TEST", "개발자 단위 테스트"), ("TASK", "이름으로 맞는 일"), ("TASK", "띄어쓰기 다른 이름")}
    item = {i["kind"]: i for i in d["items"]}
    assert d["items"][0]["title"] == "결제 API" and item["WBS"]["overdue"] and item["WBS"]["column"] == "IN_PROGRESS"
    assert {m["to"] for m in item["WBS"]["moves"]} == {"NOT_STARTED", "ON_HOLD", "DONE"}
    assert item["DEFECT"]["moves"] == [{"to": "RESOLVED", "label": "조치 완료", "note": True}]  # the assignee's own step; a note is required
    assert item["TEST"]["column"] == "TODO" and item["TEST"]["moves"] == []
    task = next(i for i in d["items"] if i["title"] == "이름으로 맞는 일")
    assert task["by_name"] and task["status"] == "TODO" and {m["to"] for m in task["moves"]} == {"IN_PROGRESS", "BLOCKED", "COMPLETED"}
    done = w["dev"].get("/api/workspace/my-work", params={"include_done": True}).json()
    assert ("TASK", "끝난 일", "DONE") in {(i["kind"], i["title"], i["column"]) for i in done["items"]}


def test_moves_offered_are_accepted_by_the_existing_apis(w, db):
    dev = w["dev"]
    assert dev.patch(f"/api/wbs/{w['wbs']}", json={"status": "DONE"}).status_code == 200
    assert dev.post(f"/api/defects/{w['defect']}/transition", json={"to": "RESOLVED", "note": "인코딩 수정"}).status_code == 200
    assert dev.patch(f"/api/tasks/{w['t']['byname']}", json={"status": "COMPLETED"}).status_code == 200
    d = dev.get("/api/workspace/my-work").json()
    cols = {i["title"]: i["column"] for i in d["items"]}
    assert "결제 API" not in cols and "이름으로 맞는 일" not in cols  # finished → only with include_done
    assert cols["DF-001 PDF 깨짐"] == "REVIEW"  # resolved, waiting for the tester
    act = {(a["what"], a["new"]) for a in dev.get("/api/workspace/developer").json()["activity"]}  # my own changes, in words
    assert ("회의 업무 · 상태", "완료") in act and ("WBS · 상태", "완료") in act and ("결함 · 상태", "조치 완료") in act


def test_my_work_scope(client, db, w):
    assert w["dev"].get("/api/workspace/my-work", params={"project": w["B"]}).status_code == 404
    assert w["pl"].get("/api/workspace/my-work").json()["items"] == []  # nothing assigned to the PL
    admin = client.get("/api/workspace/my-work").json()
    assert admin["items"] == []  # ADMIN sees every project, but nothing there is theirs


# ---- My Schedule -------------------------------------------------------------------------------------------------------------


def test_my_schedule_has_dates_only(w):
    s = w["dev"].get("/api/workspace/my-schedule").json()
    kinds = {(e["kind"], e["title"]) for e in s["entries"]}
    assert ("TASK", "이름으로 맞는 일") in kinds and ("TEST", "개발자 단위 테스트") in kinds
    assert ("MILESTONE", "통합 테스트 착수") in kinds and ("MEETING", "다음 주 점검 회의") in kinds
    assert any(k == "PROJECT_END" and t.startswith("A 내업무") for k, t in kinds) and not any(t.startswith("B 내업무") for _, t in kinds)
    assert [e["title"] for e in s["overdue"]] == ["결제 API"]
    dates = [e["date"] for e in s["entries"]]
    assert dates == sorted(dates) and all(TODAY.isoformat() <= x <= s["end"] for x in dates)
    assert w["dev"].get("/api/workspace/my-schedule", params={"days": 0}).status_code == 422
