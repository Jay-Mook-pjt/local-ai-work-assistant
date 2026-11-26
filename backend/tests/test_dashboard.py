"""PHASE K: every dashboard figure equals a direct count in the database (and the screens it links to)."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.models import ActionItem, ActionItemHistory, Meeting, MeetingMinutes, Project, ProjectIssue, Report, WorkflowExecution, WorkflowStepRun
from app.services import dashboard
from tests.history_eval import seed

TODAY = date(2026, 11, 25)  # Wednesday → week 11-23 .. 11-29
MONDAY, SUNDAY = date(2026, 11, 23), date(2026, 11, 29)


@pytest.fixture
def data(db):
    d = seed(db)
    a, b = d["A"], d["B"]
    # a meeting this week with a task, a decision, and a closed task (via history) this week
    m = Meeting(title="이번 주 점검 회의", meeting_date=date(2026, 11, 24), project_id=a.id, status="COMPLETED")
    db.add(m)
    db.flush()
    db.add(MeetingMinutes(meeting_id=m.id, meeting_summary="점검", discussion_items=[], decisions=[{"content": "배포는 다음 주 화요일로 한다.", "timestamp": "00:01:00"}],
                          open_issues=["배포 서버 권한 미확보"], next_meeting_checks=[]))
    db.add(ActionItem(meeting_id=m.id, position=0, task="배포 체크리스트 작성", assignee="김민수", deadline="금요일", status="PENDING", project_id=a.id,
                      due_date=date(2026, 11, 27)))
    t = db.scalar(select(ActionItem).where(ActionItem.task == "보고서 템플릿 작성"))
    t.status = "DONE"
    db.add(ActionItemHistory(action_item_id=t.id, project_id=a.id, field="status", old_value="PENDING", new_value="DONE", changed_by="tester",
                             source="TASKS_SCREEN", created_at=datetime(2026, 11, 24, 2, tzinfo=UTC)))
    db.add(ActionItem(meeting_id=m.id, position=1, task="취소된 업무", assignee="김민수", deadline="미확인", status="CANCELLED", project_id=a.id))
    late = db.scalar(select(ActionItem).where(ActionItem.task == "약관 원본 텍스트 수급"))
    late.due_date = date(2026, 11, 20)  # overdue
    db.add(ProjectIssue(project_id=a.id, issue_title="성능 저하", severity="HIGH", status="OPEN", review_status="CONFIRMED"))
    db.add(ProjectIssue(project_id=a.id, issue_title="해결된 문제", severity="CRITICAL", status="RESOLVED", review_status="CONFIRMED"))
    db.add(Project(project_code="OLD", name="보관 프로젝트", status="ARCHIVED"))
    r = Report(kind="WEEKLY", title="주간 보고", project_id=a.id, generation="READY", current_version=1, created_by="tester")
    db.add(r)
    ex = WorkflowExecution(workflow="weekly_report", dedupe_key="k", created_by="tester", status="WAITING", project_id=a.id)
    db.add(ex)
    db.flush()
    db.add(WorkflowStepRun(execution_id=ex.id, step="review_report", position=0, status="WAITING"))
    db.add(WorkflowExecution(workflow="weekly_report", dedupe_key="k2", created_by="tester", status="FAILED"))
    db.commit()
    return d | {"week_meeting": m}


def scalar(db, sql: str, **params) -> int:
    return db.execute(text(sql), {k: v.isoformat() if isinstance(v, date) else v for k, v in params.items()}).scalar()


def test_counts_match_the_database(db, data):
    o = dashboard.overview(db, TODAY)
    assert o.projects.total == scalar(db, "SELECT count(*) FROM projects") == 3
    assert o.projects.in_progress == scalar(db, "SELECT count(*) FROM projects WHERE status='IN_PROGRESS'")
    assert o.projects.by_status["ARCHIVED"] == 1

    assert o.week.meetings == scalar(db, "SELECT count(*) FROM meetings WHERE meeting_date BETWEEN :a AND :b", a=MONDAY, b=SUNDAY)
    assert o.week.meetings == 3 and "이번 주 점검 회의" in [m.title for m in o.this_week_meetings]  # + M8 (11-24) and a decoy-project meeting (11-23)

    open_sql = scalar(db, "SELECT count(*) FROM action_items WHERE status NOT IN ('DONE','COMPLETED','CANCELLED')")
    assert o.open_tasks == open_sql
    overdue_sql = scalar(db, "SELECT count(*) FROM action_items WHERE status NOT IN ('DONE','COMPLETED','CANCELLED') "
                             "AND (status='DELAYED' OR (due_date IS NOT NULL AND due_date < :t))", t=TODAY)
    assert o.overdue_tasks == overdue_sql == 1 and o.overdue[0].task == "약관 원본 텍스트 수급"

    assert o.week.tasks_raised == scalar(db, "SELECT count(*) FROM action_items a JOIN meetings m ON m.id=a.meeting_id "
                                             "WHERE m.meeting_date BETWEEN :a AND :b", a=MONDAY, b=SUNDAY)
    assert o.week.tasks_completed == 1  # one DONE change recorded this week
    assert o.week.tasks_due == scalar(db, "SELECT count(*) FROM action_items WHERE status NOT IN ('DONE','COMPLETED','CANCELLED') "
                                          "AND due_date BETWEEN :a AND :b", a=MONDAY, b=SUNDAY) == 1
    minutes_decisions = sum(len(mn.decisions or []) for mn in db.scalars(select(MeetingMinutes).join(Meeting, Meeting.id == MeetingMinutes.meeting_id)
                                                                         .where(Meeting.meeting_date.between(MONDAY, SUNDAY))))
    assert o.week.decisions == minutes_decisions

    assert o.pending.workflow_steps == 1 and o.pending.failed_workflows == 1 and o.pending.draft_reports == 1
    assert [r.title for r in o.recent_reports] == ["주간 보고"] and o.recent_reports[0].kind_label == "주간업무보고"


def test_open_task_figure_agrees_with_the_tasks_screen_and_old_field(client, db, data):
    d = client.get("/api/dashboard").json()
    o = d["overview"]
    assert o["open_tasks"] == len(client.get("/api/tasks", params={"status": "OPEN"}).json())
    assert o["overdue_tasks"] == len(client.get("/api/tasks", params={"overdue": True}).json())
    assert d["open_action_items"] == o["open_tasks"]  # the original figure keeps its meaning
    assert {"total_meetings", "meetings_this_month", "processing", "recent_meetings", "active_jobs", "recent_documents", "recent_action_items"} <= d.keys()


def test_project_progress_adds_up(db, data):
    o = dashboard.overview(db, TODAY)
    names = [p.name for p in o.project_progress]
    assert "보관 프로젝트" not in names  # archived projects are not charted
    for p in o.project_progress:
        assert p.tasks_done + p.tasks_in_progress + p.tasks_todo + p.tasks_overdue == p.tasks_total
        assert p.tasks_total == scalar(db, "SELECT count(*) FROM action_items a JOIN meetings m ON m.id=a.meeting_id WHERE m.project_id=:p", p=p.id)
        assert p.tasks_done == scalar(db, "SELECT count(*) FROM action_items a JOIN meetings m ON m.id=a.meeting_id WHERE m.project_id=:p "
                                         "AND a.status IN ('DONE','COMPLETED','CANCELLED')", p=p.id)
        assert p.meetings == scalar(db, "SELECT count(*) FROM meetings WHERE project_id=:p", p=p.id)
    a = next(p for p in o.project_progress if p.id == data["A"].id)
    assert a.tasks_overdue == 1 and a.last_meeting_date == date(2026, 11, 24)  # the meeting scheduled for 12-08 has not happened yet


def test_issues_put_confirmed_high_severity_first_and_skip_resolved(db, data):
    o = dashboard.overview(db, TODAY)
    assert o.key_issues[0].content == "성능 저하" and o.key_issues[0].severity == "HIGH"
    assert all(i.content != "해결된 문제" for i in o.key_issues)
    assert all(i.kind != "NEXT_CHECK" for i in o.key_issues)


def test_decisions_are_recent_first_and_never_proposals(db, data):
    from app.models import ProjectDecision

    db.add(ProjectDecision(project_id=data["A"].id, decision_content="AI 제안 결정", review_status="PROPOSED", status="ACTIVE"))
    db.commit()
    o = dashboard.overview(db, TODAY)
    assert o.recent_decisions[0].meeting_date >= date(2026, 11, 23)
    assert all(d.content != "AI 제안 결정" for d in o.recent_decisions)
    dates = [d.meeting_date or date.min for d in o.recent_decisions]
    assert dates == sorted(dates, reverse=True)


def test_empty_database(db):
    o = dashboard.overview(db, TODAY)
    assert o.projects.total == 0 and o.open_tasks == 0 and o.project_progress == [] and o.week.meetings == 0
    assert o.week.start == MONDAY and o.week.end == SUNDAY


def test_week_boundaries(db, data):
    sunday = dashboard.overview(db, date(2026, 11, 29))
    assert (sunday.week.start, sunday.week.end) == (MONDAY, SUNDAY)
    next_monday = dashboard.overview(db, date(2026, 11, 30))
    assert next_monday.week.start == date(2026, 11, 30) and next_monday.week.meetings == 0
    assert timedelta(days=6) == next_monday.week.end - next_monday.week.start
