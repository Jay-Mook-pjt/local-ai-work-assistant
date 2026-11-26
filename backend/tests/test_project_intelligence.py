"""PI-8: project intelligence dashboard — every figure checked against the DB and the other screens,
basis labels (record / minutes / AI), future meetings left out, project scope, read-only."""

from datetime import timedelta

from sqlalchemy import func, select

from app.models import ActionItem, AuditLog, Meeting, MeetingMinutes, ProjectDecision, ProjectIssue
from app.services.task import CLOSED
from tests.test_risk import D0, T, data  # noqa: F401 - the same scenario as PI-7


def get(client, pid):
    r = client.get(f"/api/projects/{pid}/intelligence")
    assert r.status_code == 200, r.text
    return r.json()


def test_task_figures_match_the_db_and_the_tasks_screen(client, db, data):  # noqa: F811
    pid = data["P"].id
    data["T"][0].status = "COMPLETED"  # an earlier row of the chain, finished
    data["U"].due_date = T - timedelta(days=2)  # overdue
    data["T"][2].due_date = T + timedelta(days=3)  # open, not yet due
    db.add(ActionItem(meeting_id=data["M"][1].id, position=9, task="취소된 업무", assignee="김민수", deadline="미확인", status="CANCELLED", project_id=pid))
    db.commit()
    tk = get(client, pid)["tasks"]
    mids = select(Meeting.id).where(Meeting.project_id == pid)
    rows = list(db.scalars(select(ActionItem).where(ActionItem.meeting_id.in_(mids))))
    assert tk["total"] == len(rows) == len(client.get("/api/tasks", params={"project": pid, "status": "ALL"}).json())
    assert tk["open"] == sum(1 for a in rows if a.status not in CLOSED) == len(client.get("/api/tasks", params={"project": pid}).json())
    assert tk["overdue"] == 1 == len(client.get("/api/tasks", params={"project": pid, "overdue": True}).json())
    assert tk["overdue_items"][0]["id"] == data["U"].id
    assert (tk["completed"], tk["cancelled"]) == (1, 1) and sum(tk["by_status"].values()) == tk["total"]
    assert tk["unassigned_open"] == 1
    pr = get(client, pid)["progress"]
    assert pr["completion_rate"] == round(1 / (tk["total"] - 1), 3) and pr["counted_tasks"] == tk["total"] - 1


def test_progress_and_future_meetings(client, db, data):  # noqa: F811
    p = data["P"]
    p.start_date, p.end_date = D0, D0 + timedelta(days=46)
    db.commit()
    body = get(client, p.id)
    pr = body["progress"]
    assert (pr["meetings_total"], pr["meetings_held"], pr["meetings_upcoming"]) == (4, 3, 1)
    assert pr["latest_meeting"]["id"] == data["M"][2].id and pr["next_meeting"]["id"] == data["FUT"].id and pr["first_meeting"]["id"] == data["M"][0].id
    assert pr["days_since_latest"] == 9
    assert pr["period"] == {"start": D0.isoformat(), "end": (D0 + timedelta(days=46)).isoformat(), "total_days": 46, "elapsed_days": 23,
                            "remaining_days": 23, "elapsed_rate": 0.5}
    assert [m["id"] for m in body["recent_meetings"]] == [m.id for m in reversed(data["M"])]  # newest first, the future one not included


def test_recent_meetings_counts(client, db, data):  # noqa: F811
    body = get(client, data["P"].id)
    for m in body["recent_meetings"]:
        assert m["tasks"] == db.scalar(select(func.count()).select_from(ActionItem).where(ActionItem.meeting_id == m["id"]))
        mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m["id"]))
        assert m["decisions"] == len(mn.decisions)
        assert m["summary"] == mn.meeting_summary
    assert body["basis"]["recent_meetings"] == "MINUTES" and body["basis"]["tasks"] == "RECORD" and body["basis"]["risk_summary"] == "AI"


def test_repeated_issues_decisions_and_schedule(client, db, data):  # noqa: F811
    pid = data["P"].id
    t3 = data["T"][2]
    r = client.patch(f"/api/tasks/{t3.id}", json={"due_date": (T + timedelta(days=5)).isoformat()})
    assert r.status_code == 200
    r = client.patch(f"/api/tasks/{t3.id}", json={"due_date": (T + timedelta(days=9)).isoformat()})  # a real reschedule on the tasks screen
    body = get(client, pid)
    ri = body["repeated_issues"]
    assert ri["total"] == 1 and ri["items"][0]["count"] == 3 and [m["id"] for m in ri["items"][0]["meetings"]] == [m.id for m in data["M"]]
    assert not ri["items"][0]["resolved"]
    issue = ProjectIssue(project_id=pid, meeting_id=data["M"][2].id, issue_title="테스트 서버의 사양이 부족함", status="RESOLVED", review_status="CONFIRMED")
    db.add(issue)
    fut = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == data["FUT"].id))
    fut.decisions = [{"content": "운영 서버 오픈일은 12월 30일로 변경한다.", "evidence": "", "timestamp": "00:01:00"}]  # not held yet
    db.commit()
    from app.intelligence import rules

    rules.sync_project(db, pid)
    body = get(client, pid)
    assert body["repeated_issues"]["items"][0]["resolved"] is True
    dc = body["decision_changes"]
    assert [e["kind"] for e in dc["items"]] == ["CONFLICT", "CHANGE"] and dc["changes"] == 1 and dc["conflicts"] == 1
    assert dc["items"][0]["date"] == data["M"][2].meeting_date.isoformat() and "12월 3일" in dc["items"][0]["to"]
    sc = body["schedule_changes"]
    kinds = sorted((x["kind"], x["source"]) for x in sc["items"])
    assert kinds == [("APPLIED", "TASKS_SCREEN"), ("CHANGED", "RULE"), ("NEEDS_CONFIRMATION", "RULE")]  # setting a first due date is not a change
    assert sc["unconfirmed"] == 1 and sc["total"] == 3
    applied = next(x for x in sc["items"] if x["kind"] == "APPLIED")
    assert applied["before"] == (T + timedelta(days=5)).isoformat() and applied["source_label"] == "업무 화면 수정"
    changed = next(x for x in sc["items"] if x["kind"] == "CHANGED")
    assert (changed["before"], changed["after"]) == ("11월 20일", "11월 25일")  # not '11월 20일 (11월 20일)'


def test_tidy():
    from app.intelligence.overview import _tidy

    assert _tidy("11월 20일 (11월 20일)") == "11월 20일"
    assert _tidy("이번 달 말 (11월 30일)") == "이번 달 말 (11월 30일)"
    assert _tidy(None) is None and _tidy("다음 주 금요일") == "다음 주 금요일"


def test_risk_section_is_the_risk_tab(client, db, data):  # noqa: F811
    pid = data["P"].id
    body = get(client, pid)
    tab = client.get(f"/api/projects/{pid}/risks").json()
    assert body["risk"]["overall"] == tab["overall"] and body["risk"]["open"] == len(tab["signals"])
    assert [s["id"] for s in body["risk"]["top"]] == [s["id"] for s in tab["signals"][:5]]
    assert body["risk"]["summary"] is None


def test_next_checks(client, db, data):  # noqa: F811
    pid = data["P"].id
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == data["M"][2].id))
    mn.next_meeting_checks = ["오픈일 최종 확인", "  "]
    fut = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == data["FUT"].id))
    fut.next_meeting_checks = ["미래 회의의 확인 사항"]
    db.commit()
    nc = get(client, pid)["next_checks"]
    assert nc["from_meeting"]["id"] == data["M"][2].id
    minutes = [i for i in nc["items"] if i["basis"] == "MINUTES"]
    assert [i["text"] for i in minutes] == ["오픈일 최종 확인"]
    rule = [i for i in nc["items"] if i["basis"] == "RECORD"]
    assert len(rule) == 1 and "운영 서버 오픈일" in rule[0]["text"] and "확인" in rule[0]["text"]  # the conflicting decision thread
    assert nc["next_briefing"] is None


def test_scope_cache_and_read_only(client, db, data):  # noqa: F811
    pid, qid = data["P"].id, data["Q"].id

    def snap():
        return ([(a.id, a.assignee, a.deadline, a.status, a.due_date) for a in db.scalars(select(ActionItem).order_by(ActionItem.id))],
                [(i.id, i.status) for i in db.scalars(select(ProjectIssue))], [(d.id, d.status) for d in db.scalars(select(ProjectDecision))])

    before = snap()
    first = get(client, pid)
    second = get(client, pid)
    assert second["snapshot_cached"] is True and second["tasks"] == first["tasks"]
    assert snap() == before
    q_meetings = {m.id for m in db.scalars(select(Meeting).where(Meeting.project_id == qid))}
    text = str(first)
    assert not any(m in text for m in q_meetings)
    other = get(client, qid)
    assert other["progress"]["meetings_held"] == 1 and other["repeated_issues"]["total"] == 0 and other["risk"]["overall"]["level"] == "UNDETERMINED"
    assert client.get("/api/projects/" + "0" * 32 + "/intelligence").status_code == 404
    assert client.get("/api/projects/../intelligence").status_code in (404, 422)
    assert not db.scalar(select(AuditLog).where(AuditLog.action.like("%INTELLIGENCE%")))  # a read leaves no change record


def test_empty_project(client, db):
    from app.models import Project

    p = Project(project_code="EMPTY", name="빈 프로젝트")
    db.add(p)
    db.commit()
    body = get(client, p.id)
    assert body["progress"]["latest_meeting"] is None and body["progress"]["completion_rate"] is None and body["progress"]["period"] is None
    assert body["tasks"]["total"] == 0 and body["recent_meetings"] == [] and body["next_checks"]["items"] == []
    assert body["risk"]["overall"]["level"] == "UNDETERMINED"


def test_approved_first_due_date_counts_and_briefing_shows_spoken_changes(client, db, data):  # noqa: F811
    """PI-9 findings: a due date first set by approving a spoken change IS a schedule change; the briefing lists spoken deadline changes."""
    from app.models import ActionItemHistory

    t1 = data["T"][0]
    db.add(ActionItemHistory(action_item_id=t1.id, project_id=data["P"].id, field="due_date", old_value=None, new_value="2026-11-25", changed_by="tester",
                             source="APPROVAL", evidence="기한을 11월 25일로 변경"))
    db.commit()
    sc = get(client, data["P"].id)["schedule_changes"]
    assert sorted(x["source"] for x in sc["items"]) == ["APPROVAL", "RULE", "RULE"]
    r = client.post(f"/api/projects/{data['P'].id}/briefings", json={"scheduled_date": (T + timedelta(days=1)).isoformat(), "agenda": ["약관 원본 텍스트 수급"]})
    assert r.status_code == 201, r.text
    texts = [i["text"] for i in r.json()["content"]["sections"]["schedule_changes"]["items"]]
    assert any(t.startswith("[기한 변경]") and "11월 25일" in t for t in texts) and any(t.startswith("[기한 확인 필요]") and "다음 주 금요일" in t for t in texts), texts


def test_briefing_schedule_text_has_no_repeated_dates(client, db, data):  # noqa: F811
    r = client.post(f"/api/projects/{data['P'].id}/briefings", json={"scheduled_date": (T + timedelta(days=1)).isoformat(), "agenda": ["약관"]})
    texts = [i["text"] for i in r.json()["content"]["sections"]["schedule_changes"]["items"]]
    assert texts and not any("(11월 20일)" in t or "(11월 25일)" in t for t in texts), texts
