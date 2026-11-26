"""PHASE J: workflows — step chain, approval gates, retry of the failed step only, duplicate prevention, history."""

from datetime import date

import pytest
from sqlalchemy import func, select

from app.ai import registry
from app.db.session import SessionLocal
from app.models import AudioFile, AuditLog, Job, Meeting, MeetingMinutes, OutboundEmail, Report, WorkflowExecution, WorkflowStepRun
from app.services import background_jobs
from app.workflows import engine
from app.workflows.definitions import _report  # noqa: F401 - registers definitions
from tests.history_eval import seed
from tests.test_email import smtp  # noqa: F401 - fixture
from tests.test_reports import FakeReportLLM


@pytest.fixture
def data(db):
    return seed(db)


@pytest.fixture
def fake():
    f = FakeReportLLM()
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


def run_jobs() -> None:
    with SessionLocal() as s:
        while (job := background_jobs.claim_next(s, "test")) is not None:
            background_jobs.run(s, job)
        engine.tick(s)


def steps(client, ex_id) -> dict[str, str]:
    return {s["name"]: s["status"] for s in client.get(f"/api/workflow-executions/{ex_id}").json()["steps"]}


def weekly(client, project_id, **kw):
    return client.post("/api/workflows/weekly_report/run", json={"project_id": project_id, "period_start": "2026-11-16", "period_end": "2026-11-24"} | kw)


def test_definitions_are_listed(client):
    names = {d["name"]: d for d in client.get("/api/workflows").json()}
    assert set(names) == {"meeting_to_report", "weekly_report"}
    kinds = [s["kind"] for s in names["meeting_to_report"]["steps"]]
    assert kinds == ["WAIT", "APPROVAL", "AUTO", "WAIT", "APPROVAL", "USER"]


def test_weekly_report_flow_stops_at_every_approval(client, db, data, fake, smtp):
    a = data["A"]
    r = weekly(client, a.id)
    assert r.status_code == 201
    ex = r.json()
    assert ex["status"] == "WAITING" and ex["current_step"] == "wait_report" and ex["context"]["report_id"]
    rid = ex["context"]["report_id"]
    assert steps(client, ex["id"]) == {"draft_report": "DONE", "wait_report": "WAITING", "review_report": "PENDING", "send_mail": "PENDING"}

    run_jobs()  # the report draft job finishes; the tick moves the workflow to the approval
    d = client.get(f"/api/workflow-executions/{ex['id']}").json()
    assert d["current_step"] == "review_report" and d["status"] == "WAITING"
    review = next(s for s in d["steps"] if s["name"] == "review_report")
    assert review["kind"] == "APPROVAL" and review["link"] == f"/reports/{rid}" and "확정" in review["guide"]
    assert db.get(Report, rid).status == "DRAFT"  # nothing is finalised before the person approves
    pend = client.get("/api/workflow-approvals").json()
    assert [(p["execution_id"], p["step"]["name"]) for p in pend] == [(ex["id"], "review_report")]

    assert client.post(f"/api/workflow-executions/{ex['id']}/steps/send_mail/approve", json={}).status_code == 409  # not the waiting step
    ok = client.post(f"/api/workflow-executions/{ex['id']}/steps/review_report/approve", json={"note": "확인함"})
    assert ok.status_code == 200 and ok.json()["current_step"] == "send_mail"
    db.expire_all()
    assert db.get(Report, rid).status == "FINAL"
    assert db.scalar(select(func.count()).select_from(OutboundEmail)) == 0  # the workflow never sends mail

    # the person sends from the mail screen (its own preview + approval); the step notices it
    body = {"kind": "REPORT", "report_id": rid, "to": ["lead@example.com"], "cc": [], "attachments": []}
    pv = client.post("/api/outbound/preview", json=body).json()
    assert client.post("/api/outbound/send", json=body | {"subject": pv["subject"], "body": pv["body"], "content_hash": pv["content_hash"], "confirm": True}).status_code == 200
    run_jobs()
    final = client.get(f"/api/workflow-executions/{ex['id']}").json()
    assert final["status"] == "COMPLETED" and all(s["status"] == "DONE" for s in final["steps"])
    assert next(s for s in final["steps"] if s["name"] == "review_report")["decided_by"] == "tester"
    actions = [x.action for x in db.scalars(select(AuditLog).where(AuditLog.target_id == ex["id"]))]
    assert actions == ["WORKFLOW_START", "APPROVE"]


def test_duplicate_runs_are_refused(client, db, data, fake):
    a = data["A"]
    assert weekly(client, a.id).status_code == 201
    assert weekly(client, a.id).status_code == 409
    assert weekly(client, a.id, period_start="2026-11-09", period_end="2026-11-15").status_code == 201  # another week is another run
    assert client.post("/api/workflows/weekly_report/run", json={}).status_code == 422
    assert client.post("/api/workflows/nope/run", json={}).status_code == 404


def test_reject_ends_the_run_and_keeps_the_draft(client, db, data, fake):
    ex = weekly(client, data["A"].id).json()
    run_jobs()
    r = client.post(f"/api/workflow-executions/{ex['id']}/steps/review_report/reject", json={"note": "수치 확인 필요"}).json()
    assert r["status"] == "REJECTED" and "수치 확인 필요" in r["error"]
    db.expire_all()
    assert db.get(Report, ex["context"]["report_id"]).status == "DRAFT"
    assert weekly(client, data["A"].id).status_code == 201  # a rejected run no longer blocks a new one


def test_skip_only_where_allowed(client, db, data, fake):
    ex = weekly(client, data["A"].id).json()
    assert client.post(f"/api/workflow-executions/{ex['id']}/steps/wait_report/skip", json={}).status_code == 409
    run_jobs()
    client.post(f"/api/workflow-executions/{ex['id']}/steps/review_report/approve", json={})
    r = client.post(f"/api/workflow-executions/{ex['id']}/steps/send_mail/skip", json={"note": "구두 보고"}).json()
    assert r["status"] == "COMPLETED" and next(s for s in r["steps"] if s["name"] == "send_mail")["status"] == "SKIPPED"


def test_failed_step_is_retried_alone(client, db, data, fake, monkeypatch):
    from app.services.report import service as rservice

    calls = {"n": 0}
    real = rservice.create

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("디스크 오류")
        return real(*a, **kw)

    monkeypatch.setattr(rservice, "create", flaky)
    ex = weekly(client, data["A"].id).json()
    assert ex["status"] == "FAILED" and "보고서 초안 요청" in ex["error"] and "디스크 오류" in ex["error"]
    assert client.post(f"/api/workflow-executions/{ex['id']}/steps/review_report/approve", json={}).status_code == 409
    r = client.post(f"/api/workflow-executions/{ex['id']}/retry").json()
    assert r["status"] == "WAITING" and r["current_step"] == "wait_report"
    draft = next(s for s in r["steps"] if s["name"] == "draft_report")
    assert draft["status"] == "DONE" and draft["attempt"] == 2 and calls["n"] == 2
    assert db.scalar(select(func.count()).select_from(Report)) == 1
    assert client.post(f"/api/workflow-executions/{ex['id']}/retry").status_code == 409  # only FAILED runs


def test_report_draft_failure_retry_regenerates(client, db, data, fake):
    ex = weekly(client, data["A"].id).json()
    rid = ex["context"]["report_id"]
    with SessionLocal() as s:  # the draft job fails outright (not the LLM fallback)
        r = s.get(Report, rid)
        r.generation, r.generation_message = "FAILED", "초안을 만드는 중 오류가 발생했습니다"
        s.query(background_jobs.BackgroundJob).delete()
        s.commit()
        engine.tick(s)
    d = client.get(f"/api/workflow-executions/{ex['id']}").json()
    assert d["status"] == "FAILED" and "오류" in d["error"]
    r = client.post(f"/api/workflow-executions/{ex['id']}/retry").json()
    assert r["status"] == "WAITING" and r["current_step"] == "wait_report"
    run_jobs()  # regenerate queued a new draft job
    assert client.get(f"/api/workflow-executions/{ex['id']}").json()["current_step"] == "review_report"


def test_meeting_workflow_analysis_states(client, db, data, fake):
    a = data["A"]
    bare = Meeting(title="음성 없는 회의", meeting_date=date(2026, 11, 20), project_id=a.id)
    db.add(bare)
    db.commit()
    r = client.post("/api/workflows/meeting_to_report/run", json={"meeting_id": bare.id}).json()
    assert r["status"] == "FAILED" and "음성 파일이 없습니다" in r["error"]

    # audio present, nothing analysed yet → the workflow starts the analysis and waits
    db.add(AudioFile(meeting_id=bare.id, original_filename="a.wav", stored_path="audio/original/x.wav", size_bytes=10, mime_type="audio/wav"))
    db.commit()
    r = client.post(f"/api/workflow-executions/{r['id']}/retry").json()
    assert r["status"] == "WAITING" and "회의 분석" in next(s for s in r["steps"] if s["name"] == "analyze")["message"]
    job = db.scalar(select(Job).where(Job.meeting_id == bare.id))
    assert job is not None and job.status == "PENDING"
    with SessionLocal() as s:  # the pipeline fails
        j = s.get(Job, job.id)
        j.status, j.error = "FAILED", "STT 실패"
        s.commit()
        engine.tick(s)
    d = client.get(f"/api/workflow-executions/{r['id']}").json()
    assert d["status"] == "FAILED" and "STT 실패" in d["error"]
    d = client.post(f"/api/workflow-executions/{r['id']}/retry").json()  # retry → a new analysis job
    assert db.scalar(select(func.count()).select_from(Job).where(Job.meeting_id == bare.id)) == 2
    with SessionLocal() as s:  # the second analysis succeeds
        j = s.scalars(select(Job).where(Job.meeting_id == bare.id, Job.status == "PENDING")).one()
        j.status = "COMPLETED"
        s.add(MeetingMinutes(meeting_id=bare.id, meeting_summary="요약", discussion_items=[], decisions=[], open_issues=[], next_meeting_checks=[]))
        s.commit()
        engine.tick(s)
    d = client.get(f"/api/workflow-executions/{r['id']}").json()
    assert d["current_step"] == "review_minutes" and d["status"] == "WAITING"
    assert next(s for s in d["steps"] if s["name"] == "review_minutes")["link"] == f"/meetings/{bare.id}"


def test_meeting_workflow_with_existing_minutes_runs_to_report(client, db, data, fake):
    m4 = data["M"]["M4"]
    r = client.post("/api/workflows/meeting_to_report/run", json={"meeting_id": m4.id}).json()
    assert r["current_step"] == "review_minutes" and steps(client, r["id"])["analyze"] == "DONE"
    assert client.post("/api/workflows/meeting_to_report/run", json={"meeting_id": m4.id}).status_code == 409
    client.post(f"/api/workflow-executions/{r['id']}/steps/review_minutes/approve", json={})
    run_jobs()
    d = client.get(f"/api/workflow-executions/{r['id']}").json()
    assert d["current_step"] == "review_report" and db.get(Report, d["context"]["report_id"]).kind == "MEETING"


def test_cancel_and_lease(client, db, data, fake):
    ex = weekly(client, data["A"].id).json()
    with SessionLocal() as s:  # another process holds the lease → advance returns without touching it
        assert engine._lease(s, ex["id"])  # noqa: SLF001
        before = s.get(WorkflowExecution, ex["id"]).updated_at
        engine.advance(s, ex["id"])
        assert s.get(WorkflowExecution, ex["id"]).updated_at == before
        engine._release(s, ex["id"])  # noqa: SLF001
    c = client.post(f"/api/workflow-executions/{ex['id']}/cancel").json()
    assert c["status"] == "CANCELLED" and all(s["status"] in ("DONE", "SKIPPED") for s in c["steps"])
    assert client.post(f"/api/workflow-executions/{ex['id']}/cancel").status_code == 409
    assert db.get(Report, ex["context"]["report_id"]) is not None  # cancelling deletes nothing


def test_step_crash_is_visible(client, db, data, fake, monkeypatch):
    import app.workflows.definitions as defs

    monkeypatch.setattr(defs.rservice, "create", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    ex = weekly(client, data["A"].id).json()
    run_ = db.scalar(select(WorkflowStepRun).where(WorkflowStepRun.execution_id == ex["id"], WorkflowStepRun.step == "draft_report"))
    assert ex["status"] == "FAILED" and run_.status == "FAILED" and "boom" in run_.error


def test_requires_login(anon):
    assert anon.get("/api/workflows").status_code == 401
    assert anon.post("/api/workflows/weekly_report/run", json={}).status_code == 401
