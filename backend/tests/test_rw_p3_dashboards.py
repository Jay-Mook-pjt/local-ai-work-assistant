"""Role-based workspace PHASE 3: PL / developer / QA dashboards (GET /api/workspace/{pl,developer,qa}).

Every number is a count of existing rows; another project's rows never appear; nothing is made up when empty."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.models import ActionItem, Defect, Deliverable, DeliverableType, Meeting, Requirement, TestCase, TestResult, TestRun, TraceabilityLink, User, WbsItem
from tests.test_si_access import uid, user_client

TODAY = date.today()


@pytest.fixture
def w(client, db):
    """A: dev (DEVELOPER, display name 홍개발), qa (TESTER), pl (PL). B: nobody but the admin — its rows must never show."""
    ids = {k: client.post("/api/projects", json={"name": f"{k} 대시보드", "project_code": f"DB{k}"}).json()["id"] for k in "AB"}
    cs = {n: user_client(db, n) for n in ("dev", "qa", "pl", "out")}
    db.get(User, uid(db, "dev")).display_name = "홍개발"
    db.commit()
    for n, role in (("dev", "DEVELOPER"), ("qa", "TESTER"), ("pl", "PL")):
        assert client.post(f"/api/projects/{ids['A']}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    dev, A, B = uid(db, "dev"), ids["A"], ids["B"]

    def wbs(pid, title, **kw):
        it = WbsItem(project_id=pid, title=title, **kw)
        db.add(it)
        db.flush()
        return it

    late = wbs(A, "결제 API 연동", assignee_user_id=dev, planned_start=TODAY - timedelta(days=5), planned_end=TODAY - timedelta(days=1), status="IN_PROGRESS", progress=40)
    wbs(A, "청약서 출력", assignee_user_id=dev, planned_start=TODAY - timedelta(days=2), planned_end=TODAY, status="NOT_STARTED")
    wbs(A, "완료된 일", assignee_user_id=dev, planned_end=TODAY, status="DONE", progress=100)
    wbs(A, "담당 없는 일", planned_end=TODAY + timedelta(days=30))
    wbs(B, "다른 프로젝트 일", assignee_user_id=dev, planned_end=TODAY)  # not visible to dev
    dt = DeliverableType(project_id=A, code="PROG_DESIGN", name="프로그램 설계서")
    db.add(dt)
    db.flush()
    db.add_all([
        Defect(project_id=A, df_no=1, df_code="DF-001", title="PDF 깨짐", severity="CRITICAL", status="REOPENED", assignee_user_id=dev, assignee_name="홍개발", created_by="qa"),
        Defect(project_id=A, df_no=2, df_code="DF-002", title="오타", severity="MINOR", status="RESOLVED", assignee_user_id=dev, created_by="qa"),
        Defect(project_id=B, df_no=1, df_code="DF-001", title="B 결함", status="OPEN", assignee_user_id=dev, created_by="admin"),
        Deliverable(project_id=A, type_id=dt.id, title="프로그램 설계서", status="REVIEW", reviewer_user_id=dev, reviewer_name="홍개발", created_by="pl"),
    ])
    req = Requirement(project_id=A, req_no=1, req_code="REQ-001", title="결제 응답 3초", status="APPROVED", created_by="pl")
    req2 = Requirement(project_id=A, req_no=2, req_code="REQ-002", title="테스트 없는 요구사항", status="APPROVED", created_by="pl")
    db.add_all([req, req2])
    db.flush()
    db.add(TraceabilityLink(project_id=A, source_type="REQUIREMENT", source_id=req.id, target_type="WBS", target_id=late.id, relation_type="IMPLEMENTS", created_by="pl"))
    tc = TestCase(project_id=A, tc_no=1, tc_code="TC-001", title="결제 정상", steps=["결제"], created_by="qa")
    tc2 = TestCase(project_id=A, tc_no=2, tc_code="TC-002", title="결제 실패", steps=["결제"], created_by="qa")
    db.add_all([tc, tc2])
    db.flush()
    db.add(TraceabilityLink(project_id=A, source_type="TEST_CASE", source_id=tc.id, target_type="REQUIREMENT", target_id=req.id, relation_type="VALIDATES", created_by="qa"))
    run = TestRun(project_id=A, name="1차 통합", status="IN_PROGRESS", owner_user_id=uid(db, "qa"), created_by="qa")
    db.add(run)
    db.flush()
    db.add_all([TestResult(project_id=A, test_run_id=run.id, test_case_id=tc.id, result="PASS"),
                TestResult(project_id=A, test_run_id=run.id, test_case_id=tc2.id, result="NOT_RUN")])
    m = Meeting(title="A 회의", meeting_date=TODAY, project_id=A, created_by="pl")
    db.add(m)
    db.flush()
    db.add(ActionItem(meeting_id=m.id, project_id=A, task="회의에서 나온 일", assignee="홍개발", deadline="", status="OPEN", evidence="", timestamp="",
                      due_date=TODAY + timedelta(days=30)))
    db.commit()
    return {**ids, **cs}


def test_developer_dashboard_counts_only_my_visible_work(w):
    d = w["dev"].get("/api/workspace/developer").json()
    titles = [i["title"] for i in d["items"]]
    assert "다른 프로젝트 일" not in titles and not any("B 결함" in t for t in titles)  # project B is not visible
    assert "완료된 일" not in titles and "담당 없는 일" not in titles
    assert set(titles) == {"결제 API 연동", "청약서 출력", "DF-001 PDF 깨짐", "회의에서 나온 일"}  # RESOLVED defect is no longer open
    assert titles[0] == "결제 API 연동"  # overdue first
    m = d["metrics"]
    assert (m["today"], m["overdue"], m["in_progress"], m["defects"], m["reviews"], m["total"]) == (1, 1, 1, 1, 1, 4)
    task = next(i for i in d["items"] if i["kind"] == "TASK")
    assert task["by_name"] is True  # matched by display name until PHASE 4 links tasks to accounts
    assert [r["code"] for r in d["requirement_changes"]] == ["REQ-001"] and d["requirement_changes"][0]["via"] == ["결제 API 연동"]
    texts = " / ".join(a["text"] for a in d["attention"])
    assert "마감이 지난 업무 1건" in texts and "시작 전인 WBS 1건" in texts and "다시 열린 결함 1건" in texts and "요구사항 변경 1건" in texts


def test_qa_dashboard_runs_retest_and_coverage(w):
    q = w["qa"].get("/api/workspace/qa").json()
    assert q["runs_are_mine"] is True and [r["name"] for r in q["runs"]] == ["1차 통합"]
    assert q["metrics"]["not_run"] == 1 and q["metrics"]["pass_rate"] == 0.5
    assert [d["title"] for d in q["retest"]] == ["DF-002 오타"]  # RESOLVED → waiting for the tester
    assert q["metrics"]["coverage"] == 0.5 and [r["code"] for r in q["uncovered"]] == ["REQ-002"]


def test_pl_dashboard_team_load_and_schedule(w, db):
    p = w["pl"].get("/api/workspace/pl").json()
    m = p["metrics"]
    assert (m["overdue"], m["unassigned"], m["reviews"], m["defects"], m["critical"]) == (1, 1, 1, 1, 1)
    dev = next(t for t in p["team"] if t["user_id"] == uid(db, "dev"))
    assert (dev["open"], dev["in_progress"], dev["overdue"], dev["defects"], dev["roles"]) == (2, 1, 1, 1, ["개발자"])
    assert p["team"][0]["user_id"] == uid(db, "dev")  # the most overdue first
    assert [s["title"] for s in p["schedule"]] == ["결제 API 연동", "청약서 출력"]
    assert [i["title"] for i in p["issues"]] == ["DF-001 PDF 깨짐"]
    assert p["tests"][0]["pass_rate"] == 0.5


def test_empty_workspace_has_no_made_up_numbers(w):
    d = w["out"].get("/api/workspace/developer").json()
    assert d["items"] == [] and d["projects"] == [] and all(v == 0 for v in d["metrics"].values())
    q = w["out"].get("/api/workspace/qa").json()
    assert q["metrics"]["pass_rate"] is None and q["metrics"]["coverage"] is None  # unknown, not 0 %
    assert w["out"].get("/api/workspace/pl").json()["metrics"]["progress"] is None


def test_project_filter_and_hidden_project(client, w):
    assert w["dev"].get("/api/workspace/developer", params={"project": w["B"]}).status_code == 404  # like a missing project
    assert w["dev"].get("/api/workspace/developer", params={"project": w["A"]}).json()["metrics"]["total"] == 4
    admin_b = client.get("/api/workspace/developer", params={"project": w["B"]}).json()
    assert admin_b["projects"][0]["code"] == "DBB" and admin_b["items"] == []  # admin sees B, but has no work there
    assert w["dev"].get("/api/workspace/developer", params={"project": "not-an-id"}).status_code == 422
