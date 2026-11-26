"""PHASE E: tasks across projects — display statuses, overdue, duplicates, history, scope."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import ActionItem, ActionItemHistory, Meeting, MeetingMinutes, Project, ProjectDecision, ProjectIssue
from app.services import task as T
from tests.conftest import make_meeting

TODAY = date.today()


@pytest.fixture
def world(client, db):
    a = Project(project_code="A", name="방카슈랑스")
    b = Project(project_code="B", name="RDA")
    db.add_all([a, b])
    db.flush()
    ma = Meeting(title="A 1차", meeting_date=date(2026, 11, 10), project_id=a.id, status="COMPLETED")
    mb = Meeting(title="B 1차", meeting_date=date(2026, 11, 12), project_id=b.id, status="COMPLETED")
    mx = Meeting(title="미지정 회의", meeting_date=date(2026, 11, 13), status="COMPLETED")
    db.add_all([ma, mb, mx])
    db.flush()
    for m in (ma, mb, mx):
        db.add(MeetingMinutes(meeting_id=m.id, meeting_summary="요약", decisions=[{"content": f"{m.title} 결정", "evidence": "", "timestamp": "00:01:00"}],
                              open_issues=[f"{m.title} 미결"], next_meeting_checks=[f"{m.title} 확인"]))
    tasks = {}
    for m, name, status, due in ((ma, "약관 원본 텍스트 수급", "PENDING", TODAY - timedelta(days=1)), (ma, "보고서 템플릿 작성", "IN_PROGRESS", TODAY),
                                 (ma, "RPA 스케줄 조정", "DELAYED", None), (ma, "완료된 업무", "DONE", TODAY - timedelta(days=9)),
                                 (ma, "보류 업무", "ON_HOLD", None), (mb, "B 업무", "PENDING", None), (mx, "미지정 업무", "UNKNOWN", None)):
        t = ActionItem(meeting_id=m.id, task=name, assignee="김민수" if m is ma else "이지은", status=status, due_date=due, project_id=m.project_id)
        db.add(t)
        db.flush()
        tasks[name] = t.id
    db.commit()
    return {"a": a.id, "b": b.id, "ma": ma.id, "mx": mx.id, "t": tasks}


def test_display_status_mapping_covers_every_stored_value():
    assert {k: T.display_status(k) for k in T.DISPLAY} == {
        "PENDING": "TODO", "UNKNOWN": "TODO", "IN_PROGRESS": "IN_PROGRESS", "DELAYED": "IN_PROGRESS",
        "ON_HOLD": "BLOCKED", "DONE": "COMPLETED", "COMPLETED": "COMPLETED", "CANCELLED": "CANCELLED"}
    assert set(T.STORE) == set(T.DISPLAY_STATUSES)


def test_overdue_is_computed_from_due_date_and_delayed(client, world):
    rows = {t["task"]: t for t in client.get("/api/tasks", params={"status": "ALL"}).json()}
    assert rows["약관 원본 텍스트 수급"]["is_overdue"] is True  # due yesterday, still open
    assert rows["보고서 템플릿 작성"]["is_overdue"] is False  # due today is not late yet
    assert rows["RPA 스케줄 조정"]["is_overdue"] is True and rows["RPA 스케줄 조정"]["display_status"] == "IN_PROGRESS"  # stored DELAYED
    assert rows["완료된 업무"]["is_overdue"] is False  # finished tasks are never late
    assert rows["보류 업무"]["display_status"] == "BLOCKED" and rows["미지정 업무"]["display_status"] == "TODO"
    over = [t["task"] for t in client.get("/api/tasks", params={"overdue": True}).json()]
    assert set(over) == {"약관 원본 텍스트 수급", "RPA 스케줄 조정"} and over[0] in ("약관 원본 텍스트 수급", "RPA 스케줄 조정")


def test_filters_and_project_scope(client, world):
    names = lambda **p: sorted(t["task"] for t in client.get("/api/tasks", params=p).json())  # noqa: E731
    assert names(project=world["a"]) == ["RPA 스케줄 조정", "보고서 템플릿 작성", "보류 업무", "약관 원본 텍스트 수급"]  # OPEN by default
    assert names(project=world["b"]) == ["B 업무"]
    assert names(project="none") == ["미지정 업무"]
    assert names(status="COMPLETED") == ["완료된 업무"]
    assert names(status="BLOCKED") == ["보류 업무"]
    assert names(assignee="이지은") == ["B 업무", "미지정 업무"]
    assert names(q="약관") == ["약관 원본 텍스트 수급"] and names(q="%") == []
    assert names(due_from=TODAY.isoformat(), due_to=TODAY.isoformat()) == ["보고서 템플릿 작성"]
    a_tasks = client.get("/api/tasks", params={"project": world["a"]}).json()
    assert all(t["project"]["project_code"] == "A" and t["meeting_title"] == "A 1차" for t in a_tasks)
    assert client.get("/api/tasks", params={"project": "bad"}).status_code == 422
    assert client.get("/api/tasks/assignees", params={"project": world["a"]}).json() == ["김민수"]


def test_update_records_history_and_protects_reanalysis(client, world, db):
    tid = world["t"]["약관 원본 텍스트 수급"]
    r = client.patch(f"/api/tasks/{tid}", json={"status": "BLOCKED", "blocked_reason": "고객사 회신 대기", "priority": "HIGH", "due_date": "2026-12-05"})
    assert r.status_code == 200
    t = r.json()
    assert (t["status"], t["display_status"], t["priority"], t["due_date"], t["edited_by_user"]) == ("ON_HOLD", "BLOCKED", "HIGH", "2026-12-05", True)
    hist = client.get(f"/api/tasks/{tid}/history").json()
    assert {(h["field"], h["old_value"], h["new_value"]) for h in hist} >= {("status", "PENDING", "ON_HOLD"), ("priority", None, "HIGH")}
    assert all(h["changed_by"] == "tester" and h["source"] == "TASKS_SCREEN" for h in hist)
    # same value again: no new history
    n = len(hist)
    client.patch(f"/api/tasks/{tid}", json={"status": "BLOCKED"})
    assert len(client.get(f"/api/tasks/{tid}/history").json()) == n
    # clearing a field is recorded too
    client.patch(f"/api/tasks/{tid}", json={"clear": ["due_date"]})
    assert client.get(f"/api/tasks/{tid}/history").json()[0]["field"] == "due_date"
    # the meeting's minutes are now marked edited → re-analysis needs explicit confirmation
    db.expire_all()
    assert db.scalar(select(MeetingMinutes.edited).where(MeetingMinutes.meeting_id == world["ma"])) is True
    # audit
    assert any(a["action"] == "STATUS_CHANGE" and a["target_id"] == tid for a in client.get("/api/audit-logs").json())


def test_completed_keeps_legacy_done(client, world):
    tid = world["t"]["완료된 업무"]
    r = client.patch(f"/api/tasks/{tid}", json={"status": "COMPLETED"})
    assert r.json()["status"] == "DONE"  # already "completed": stored value not rewritten
    assert client.get(f"/api/tasks/{tid}/history").json() == []


def test_update_validation(client, world):
    tid = world["t"]["B 업무"]
    assert client.patch(f"/api/tasks/{tid}", json={"status": "DONE"}).status_code == 422  # display statuses only
    assert client.patch(f"/api/tasks/{tid}", json={"start_date": "2026-12-10", "due_date": "2026-12-01"}).status_code == 422
    client.patch(f"/api/tasks/{tid}", json={"due_date": "2026-12-01"})
    assert client.patch(f"/api/tasks/{tid}", json={"start_date": "2026-12-10"}).status_code == 422  # against the stored due date
    assert client.patch(f"/api/tasks/{'0' * 32}", json={"status": "TODO"}).status_code == 404
    assert client.patch(f"/api/tasks/{tid}", json={"priority": "CRITICAL"}).status_code == 422


def test_other_change_paths_record_history(client, world, db):
    """Meeting screen status change and minutes editor also write history (all change paths)."""
    m = make_meeting(client)
    client.put(f"/api/meetings/{m['id']}/minutes", json={"meeting_summary": "요약", "action_items": [{"task": "원래 업무", "assignee": "김민수"}]})
    item = client.get(f"/api/meetings/{m['id']}/minutes").json()["action_items"][0]
    client.patch(f"/api/meetings/{m['id']}/action-items/{item['id']}", json={"status": "IN_PROGRESS"})
    client.put(f"/api/meetings/{m['id']}/minutes", json={"meeting_summary": "요약", "action_items": [{**item, "status": "IN_PROGRESS", "assignee": "이지은"}]})
    hist = {(h["field"], h["source"], h["new_value"]) for h in client.get(f"/api/tasks/{item['id']}/history").json()}
    assert hist == {("status", "MEETING_SCREEN", "IN_PROGRESS"), ("assignee", "MINUTES_EDIT", "이지은")}


def test_duplicates_are_flagged_within_a_project_only(client, world, db):
    ma, mx = world["ma"], world["mx"]
    db.add(ActionItem(meeting_id=ma, task="약관 원본 텍스트 수급 요청", status="PENDING", project_id=world["a"]))
    db.add(ActionItem(meeting_id=mx, task="약관 원본 텍스트 수급", status="PENDING"))  # same words, no project → not A's duplicate
    db.commit()
    rows = client.get("/api/tasks", params={"project": world["a"]}).json()
    dup = next(t for t in rows if t["task"] == "약관 원본 텍스트 수급")
    assert [d["task"] for d in dup["possible_duplicates"]] == ["약관 원본 텍스트 수급 요청"]
    # linked (carried-over) tasks are not duplicates
    db.get(ActionItem, world["t"]["약관 원본 텍스트 수급"]).related_action_item_id = dup["possible_duplicates"][0]["id"]
    db.commit()
    rows = client.get("/api/tasks", params={"project": world["a"]}).json()
    assert next(t for t in rows if t["task"] == "약관 원본 텍스트 수급")["possible_duplicates"] == []


def test_decisions_and_issues_lists(client, world, db):
    old = ProjectDecision(project_id=world["a"], meeting_id=world["ma"], decision_content="절사", status="CHANGED", review_status="CONFIRMED")
    db.add(old)
    db.flush()
    db.add(ProjectDecision(project_id=world["a"], meeting_id=world["ma"], decision_content="사사오입", previous_decision_id=old.id, review_status="CONFIRMED"))
    db.add(ProjectDecision(project_id=world["a"], meeting_id=world["ma"], decision_content="AI 제안", review_status="PROPOSED"))
    db.add(ProjectIssue(project_id=world["b"], meeting_id=None, issue_title="B 확정 이슈", review_status="CONFIRMED"))
    db.commit()
    rows = client.get("/api/decisions", params={"project": world["a"]}).json()
    confirmed = {r["content"]: r for r in rows if r["kind"] == "CONFIRMED"}
    assert set(confirmed) == {"절사", "사사오입"}  # AI proposals are not listed
    assert confirmed["절사"]["replaced_by"] == "사사오입" and confirmed["사사오입"]["previous"] == "절사"
    assert [r["content"] for r in rows if r["kind"] == "RECORDED"] == ["A 1차 결정"]
    assert [r["content"] for r in client.get("/api/decisions", params={"project": "none"}).json()] == ["미지정 회의 결정"]
    assert [r["content"] for r in client.get("/api/decisions", params={"status": "CHANGED"}).json()] == ["절사"]
    issues = client.get("/api/issues", params={"project": world["b"]}).json()
    assert sorted((i["kind"], i["content"]) for i in issues) == [("CONFIRMED", "B 확정 이슈"), ("NEXT_CHECK", "B 1차 확인"), ("OPEN_ISSUE", "B 1차 미결")]
    assert [i["content"] for i in client.get("/api/issues", params={"kind": "NEXT_CHECK", "q": "미지정"}).json()] == ["미지정 회의 확인"]
