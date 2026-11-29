"""SI-H: LLM change-impact suggestions, meeting → requirement / change-request candidates (approval-gated),
new risk signals (deliverables, traceability gaps) and cross-project common issues. The LLM is a fake."""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.ai import registry
from app.models import ApprovalRequest, BackgroundJob, ChangeImpact, Meeting, Project, Requirement, RequirementVersion, RiskSignal, TraceabilityLink, Transcript, utcnow
from app.services import llm_service
from tests.test_knowledge import run_jobs
from tests.test_risk import data  # noqa: F401
from tests.test_si_access import uid, user_client
from tests.test_si_deliverable import seeded  # noqa: F401
from tests.test_si_req import approve_flow, move


class Fake:
    """chat_json stand-in: returns `answer(schema, user)`; records prompts."""

    name = "fake"

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append({"system": system, "user": user, "purpose": purpose})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer(schema, user), {}

    def installed_models(self):
        return ["fake"]

    def unload_all(self):
        return []


@pytest.fixture
def llm():
    def use(answer):
        f = Fake(answer)
        registry.use_llm(f)
        return f

    yield use
    registry._llm = None  # noqa: SLF001


@pytest.fixture
def g(client, db):
    pid = client.post("/api/projects", json={"name": "AI 프로젝트", "project_code": "AIP"}).json()["id"]
    team = {}
    for name, role in (("pl", "PL"), ("kim", "MEMBER")):
        team[name] = user_client(db, name)
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, name), "project_role": role})
    req = lambda t, d="": client.post(f"/api/projects/{pid}/requirements", json={"title": t, "description": d}).json()["id"]  # noqa: E731
    r1, r2 = req("청약 내역 조회", "청약 목록을 조회한다"), req("로그인 보안", "비밀번호 규칙")
    w1 = client.post(f"/api/projects/{pid}/wbs", json={"title": "청약 조회 화면 개발"}).json()["id"]
    return {"pid": pid, "team": team, "R1": r1, "R2": r2, "W1": w1}


def _cr(client, pid, **kw):
    c = client.post(f"/api/projects/{pid}/change-requests", json={"title": "청약 내역에 해지 건 추가", "reason": "고객 요청", "description": "청약 조회에 해지 청약도 보이게"} | kw).json()
    client.post(f"/api/change-requests/{c['id']}/transition", json={"to": "SUBMITTED"})
    return c["id"]


def ref_of(user: str, needle: str) -> str:
    line = next(x for x in user.splitlines() if needle in x)
    return line.split("]")[0].lstrip("[")


# ---- change impact AI ------------------------------------------------------------------------------------


def test_ai_impacts_are_checked_and_stored_as_proposals(client, db, g, llm):
    cid = _cr(client, g["pid"], targets=[{"type": "REQUIREMENT", "id": g["R2"]}])

    def answer(schema, user):
        r1, w1 = ref_of(user, "청약 내역 조회"), ref_of(user, "청약 조회 화면 개발")
        return schema(impacts=[
            {"ref": r1, "kind": "MODIFY", "reason": "청약 조회 범위에 해지 건이 추가되어 내용 확인이 필요합니다.", "confidence": 0.97},
            {"ref": w1, "kind": "RESCHEDULE", "reason": "화면 개발 일정이 늘어날 것입니다.", "confidence": 0.6},  # predictive → dropped
            {"ref": "C99", "kind": "REVIEW", "reason": "없는 후보", "confidence": 0.5},  # not a candidate → dropped
            {"ref": r1, "kind": "REVIEW", "reason": "중복", "confidence": 0.5},  # duplicate ref
        ])

    fake = llm(answer)
    r = client.post(f"/api/change-requests/{cid}/analyze-ai")
    assert r.status_code == 202
    assert client.post(f"/api/change-requests/{cid}/analyze-ai").status_code == 409  # one job at a time
    run_jobs()
    user = fake.calls[0]["user"]
    assert "<change_request>" in user and "로그인 보안" not in user  # already a target of this request: not offered again
    im = {(i["target_type"], i["target_id"]): i for i in client.get(f"/api/change-requests/{cid}").json()["impacts"]}
    ai = im[("REQUIREMENT", g["R1"])]
    assert (ai["origin"], ai["status"], ai["impact_kind"], ai["confidence"]) == ("AI", "PROPOSED", "MODIFY", 0.9)  # capped
    assert ai["evidence"]["reason"].startswith("청약 조회 범위") and ai["evidence"]["prompt_version"] == "v1"
    assert ("WBS", g["W1"]) not in im
    job = client.get(f"/api/change-requests/{cid}").json()["ai_job"]
    assert job["status"] == "COMPLETED" and job["result"]["added"] == 1 and len(job["result"]["dropped"]) == 2
    client.post(f"/api/change-requests/{cid}/transition", json={"to": "REVIEW"})
    assert client.post(f"/api/change-requests/{cid}/request-approval").status_code == 409  # the AI proposal must be reviewed first


def test_ai_impacts_permissions_states_and_failure(client, db, g, llm):
    draft = client.post(f"/api/projects/{g['pid']}/change-requests", json={"title": "초안"}).json()["id"]
    assert client.post(f"/api/change-requests/{draft}/analyze-ai").status_code == 409
    cid = _cr(client, g["pid"])
    assert g["team"]["kim"].post(f"/api/change-requests/{cid}/analyze-ai").status_code == 403
    llm(llm_service.LLMError("Ollama 연결 실패"))
    assert g["team"]["pl"].post(f"/api/change-requests/{cid}/analyze-ai").status_code == 202
    run_jobs()
    job = client.get(f"/api/change-requests/{cid}").json()["ai_job"]
    assert job["status"] == "FAILED" and "Ollama 연결 실패" in (job["error"] or job["message"] or "")
    assert db.scalar(select(ChangeImpact).where(ChangeImpact.change_request_id == cid)) is None


def test_existing_impacts_are_never_overwritten(client, db, g, llm):
    cid = _cr(client, g["pid"])

    def answer(schema, user):  # while the model answers, the user adds the same object by hand
        ref = ref_of(user, "청약 조회 화면 개발")
        assert client.post(f"/api/change-requests/{cid}/impacts", json={"target_type": "WBS", "target_id": g["W1"], "impact_kind": "MODIFY"}).status_code == 201
        return schema(impacts=[{"ref": ref, "kind": "RESCHEDULE", "reason": "화면 범위 확인이 필요합니다.", "confidence": 0.5}])

    llm(answer)
    client.post(f"/api/change-requests/{cid}/analyze-ai")
    run_jobs()
    db.expire_all()
    rows = db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == cid)).all()
    assert [(r.origin, r.status, r.impact_kind) for r in rows] == [("USER", "CONFIRMED", "MODIFY")]
    assert client.get(f"/api/change-requests/{cid}").json()["ai_job"]["status"] == "COMPLETED"  # skipped, not a failure


# ---- meeting candidates ------------------------------------------------------------------------------------

SEGS = [
    {"start": 5.0, "end": 12.0, "text": "오늘은 청약 조회 화면 요구사항을 정리하겠습니다."},
    {"start": 750.0, "end": 760.0, "text": "청약 조회 화면에서 엑셀 다운로드가 꼭 필요합니다."},
    {"start": 1500.0, "end": 1510.0, "text": "오픈 일정을 12월 20일에서 1월 10일로 미뤄 주세요."},
]


@pytest.fixture
def mt(client, db, g):
    m = Meeting(title="요구사항 회의", meeting_date=date(2026, 11, 25), attendees=[], agenda=[], status="COMPLETED", project_id=g["pid"])
    db.add(m)
    db.flush()
    db.add(Transcript(meeting_id=m.id, language="ko", model="fake", segments=SEGS, full_text=" ".join(s["text"] for s in SEGS)))
    db.commit()
    return m.id


def cand_answer(schema, user):
    return schema(
        requirements=[
            {"title": "청약 조회 엑셀 다운로드", "description": "조회 결과를 엑셀로 내려받는다", "category": "FUNCTIONAL", "priority": "HIGH",
             "quote": "청약 조회 화면에서 엑셀 다운로드가 꼭 필요합니다", "timestamp": "00:00:01"},  # wrong time: the segment's own is kept
            {"title": "모바일 지원", "description": "", "category": "UI", "priority": "X", "quote": "모바일에서도 되어야 합니다", "timestamp": "00:20:00"},  # not said
        ],
        change_requests=[{"title": "오픈 일정 연기", "cr_type": "SCHEDULE", "reason": "고객 요청", "before": "12월 20일", "after": "1월 10일",
                          "quote": "오픈 일정을 12월 20일에서 1월 10일로 미뤄 주세요.", "timestamp": "00:25:00"}],
    )


def test_candidates_are_grounded_in_the_transcript(client, db, g, mt, llm):
    fake = llm(cand_answer)
    assert client.post(f"/api/meetings/{mt}/candidates").status_code == 202
    run_jobs()
    assert "[00:12:30] 청약 조회 화면에서 엑셀 다운로드가 꼭 필요합니다." in fake.calls[0]["user"]
    body = client.get(f"/api/meetings/{mt}/candidates").json()
    assert body["job"]["status"] == "COMPLETED" and body["job"]["result"]["requirements"] == 1 and body["job"]["result"]["change_requests"] == 1
    assert any("기록에 없음" in d for d in body["job"]["result"]["dropped"])
    c = {x["kind"]: x for x in body["candidates"]}
    req = c["REQ_CANDIDATE"]
    assert req["status"] == "PENDING" and req["proposed"]["source_ref"]["timestamp"] == "00:12:30" and req["evidence"]["quote"].startswith("청약 조회 화면")
    assert req["evidence"]["similar_to"] is None  # '청약 내역 조회' shares only two words: not the same requirement
    assert c["CR_CANDIDATE"]["proposed"]["cr_type"] == "SCHEDULE" and c["CR_CANDIDATE"]["proposed"]["source_ref"]["timestamp"] == "00:25:00"
    assert db.scalar(select(Requirement).where(Requirement.title.like("%엑셀%"))) is None  # nothing created before an approval
    # running again does not propose the same ones twice
    client.post(f"/api/meetings/{mt}/candidates")
    run_jobs()
    assert len(client.get(f"/api/meetings/{mt}/candidates").json()["candidates"]) == 2


def test_approving_candidates_creates_drafts_linked_to_the_meeting(client, db, g, mt, llm):
    llm(cand_answer)
    client.post(f"/api/meetings/{mt}/candidates")
    run_jobs()
    c = {x["kind"]: x for x in client.get(f"/api/meetings/{mt}/candidates").json()["candidates"]}
    rq, cr = c["REQ_CANDIDATE"]["id"], c["CR_CANDIDATE"]["id"]
    assert g["team"]["kim"].post(f"/api/approvals/{rq}/approve").status_code == 403
    assert client.post(f"/api/approvals/{rq}/approve", json={"edits": {"owner_user_id": "x"}}).status_code == 422
    r = g["team"]["pl"].post(f"/api/approvals/{rq}/approve", json={"edits": {"title": "청약 조회 결과 엑셀 다운로드", "priority": "MEDIUM"}})
    assert r.status_code == 200
    created = next(x for x in client.get(f"/api/meetings/{mt}/candidates").json()["candidates"] if x["kind"] == "REQ_CANDIDATE")["created"]
    assert created["title"] == "청약 조회 결과 엑셀 다운로드"  # what was created, after the edit
    req = db.get(Requirement, created["id"])
    assert (req.title, req.priority, req.status, req.source, req.source_ref["timestamp"], created["code"]) == (
        "청약 조회 결과 엑셀 다운로드", "MEDIUM", "DRAFT", "MEETING", "00:12:30", "REQ-003")
    assert db.scalar(select(TraceabilityLink).where(TraceabilityLink.source_id == req.id, TraceabilityLink.relation_type == "DERIVED_FROM",
                                                    TraceabilityLink.target_id == mt)) is not None
    assert client.post(f"/api/approvals/{cr}/approve").status_code == 200
    db.expire_all()
    from app.models import ChangeRequest

    crow = db.scalar(select(ChangeRequest).where(ChangeRequest.title == "오픈 일정 연기"))
    assert (crow.status, crow.source, crow.cr_type, crow.after_text, crow.requester_name) == ("DRAFT", "MEETING", "SCHEDULE", "1월 10일", "회의: 요구사항 회의")
    assert db.scalar(select(TraceabilityLink).where(TraceabilityLink.source_id == crow.id, TraceabilityLink.relation_type == "DISCUSSED_IN")) is not None


def test_candidate_similar_to_existing_and_permissions(client, db, g, mt, llm):
    client.post(f"/api/projects/{g['pid']}/requirements", json={"title": "청약 조회 엑셀 다운로드 기능"})
    llm(cand_answer)
    assert g["team"]["kim"].post(f"/api/meetings/{mt}/candidates").status_code == 403
    assert g["team"]["pl"].post(f"/api/meetings/{mt}/candidates").status_code == 202
    run_jobs()
    req = next(x for x in client.get(f"/api/meetings/{mt}/candidates").json()["candidates"] if x["kind"] == "REQ_CANDIDATE")
    assert req["evidence"]["similar_to"] == "REQ-003"
    out = user_client(db, "out")
    assert out.get(f"/api/meetings/{mt}/candidates").status_code == 404
    assert all(a["project_id"] != g["pid"] for a in out.get("/api/approvals").json())
    lone = Meeting(title="프로젝트 없는 회의", meeting_date=date(2026, 11, 25), attendees=[], agenda=[], status="COMPLETED")
    db.add(lone)
    db.commit()
    assert client.post(f"/api/meetings/{lone.id}/candidates").status_code == 409


def test_rule_guards_after_the_model(client, db, g, mt, llm):
    """Tasks, schedule decisions, first decisions and the same sentence twice are dropped with a reason."""
    from app.models import ActionItem

    db.add(ActionItem(meeting_id=mt, position=0, task="청약 조회 엑셀 다운로드 확인", assignee="김", deadline="미확인", status="PENDING", project_id=g["pid"]))
    db.commit()

    def answer(schema, user):
        return schema(
            requirements=[
                {"title": "청약 조회 엑셀 다운로드", "quote": "청약 조회 화면에서 엑셀 다운로드가 꼭 필요합니다"},  # = this meeting's task
                {"title": "오픈 일정 확정", "description": "1월 10일 오픈", "quote": "오픈 일정을 12월 20일에서 1월 10일로 미뤄 주세요"},  # a date decision
                {"title": "청약 조회 화면 요구사항 정리 기능", "quote": "오늘은 청약 조회 화면 요구사항을 정리하겠습니다"},  # kept
                {"title": "날짜 구분자 통일", "description": "연월일 구분자를 하나로", "quote": "오늘은 청약 조회 화면 요구사항을 정리하겠습니다"},  # a date FORMAT: kept
            ],
            change_requests=[
                {"title": "오픈 일정 연기", "cr_type": "SCHEDULE", "before": "12월 20일", "after": "1월 10일", "quote": "오픈 일정을 12월 20일에서 1월 10일로 미뤄 주세요"},
                {"title": "엑셀 기능 확정", "cr_type": "SCOPE_ADD", "before": "미정", "after": "엑셀", "quote": "청약 조회 화면에서 엑셀 다운로드가 꼭 필요합니다"},  # nothing before
            ],
        )

    llm(answer)
    client.post(f"/api/meetings/{mt}/candidates")
    run_jobs()
    body = client.get(f"/api/meetings/{mt}/candidates").json()
    assert sorted((c["kind"], c["proposed"]["title"]) for c in body["candidates"]) == [
        ("CR_CANDIDATE", "오픈 일정 연기"), ("REQ_CANDIDATE", "날짜 구분자 통일"), ("REQ_CANDIDATE", "청약 조회 화면 요구사항 정리 기능")]
    reasons = " | ".join(body["job"]["result"]["dropped"])
    assert "업무(할 일)와 같음" in reasons and "요구사항이 아님" in reasons and "처음 정한 것" in reasons


def test_a_deleted_meeting_cannot_be_approved_into_a_requirement(client, db, g, mt, llm):
    llm(cand_answer)
    client.post(f"/api/meetings/{mt}/candidates")
    run_jobs()
    rq = next(x for x in client.get(f"/api/meetings/{mt}/candidates").json()["candidates"] if x["kind"] == "REQ_CANDIDATE")["id"]
    db.get(Meeting, mt).project_id = None  # unlinked from the project
    db.commit()
    assert client.post(f"/api/approvals/{rq}/approve").status_code == 409
    db.expire_all()
    assert db.get(ApprovalRequest, rq).status == "PENDING"


# ---- risk signals ------------------------------------------------------------------------------------------


def test_trace_gap_counts_local_days(client, db, g):
    """SI-J fix: the approval time is stored in UTC; 00:30 local time today is still today (not yesterday's UTC date)."""
    move(client, g["R1"], "REVIEW")
    approve_flow(client, client, g["R1"])
    v = db.scalar(select(RequirementVersion).where(RequirementVersion.requirement_id == g["R1"]))
    v.created_at = datetime.combine(date.today() - timedelta(days=7), time(0, 30)).astimezone()  # the previous UTC day east of UTC
    db.commit()
    sig = {s["signal_type"]: s for s in client.get(f"/api/projects/{g['pid']}/risks").json()["signals"]}
    assert sig["TRACE_GAP"]["value"] == 7
    assert sig["TRACE_GAP"]["evidence"][0]["date"] == (date.today() - timedelta(days=7)).isoformat()


def test_deliverable_and_trace_gap_signals(client, db, g, seeded):  # noqa: F811
    pid = g["pid"]
    today = date.today()
    client.post(f"/api/projects/{pid}/phases/template")
    ph = {p["name"]: p["id"] for p in client.get(f"/api/projects/{pid}/phases").json()["phases"]}
    client.patch(f"/api/projects/{pid}/phases/{ph['착수']}", json={"status": "IN_PROGRESS", "actual_start": (today - timedelta(days=20)).isoformat()})
    d = client.post(f"/api/projects/{pid}/deliverables", json={"title": "착수 보고서", "type_id": seeded["COMPLETION_REPORT"],
                                                               "due_date": (today - timedelta(days=8)).isoformat()}).json()["id"]
    move(client, g["R1"], "REVIEW")
    approve_flow(client, client, g["R1"])
    v = db.scalar(select(RequirementVersion).where(RequirementVersion.requirement_id == g["R1"]))
    v.created_at = utcnow() - timedelta(days=10)
    db.commit()
    sig = {s["signal_type"]: s for s in client.get(f"/api/projects/{pid}/risks").json()["signals"]}
    assert (sig["DELIVERABLE_OVERDUE"]["value"], sig["DELIVERABLE_OVERDUE"]["level"], sig["DELIVERABLE_OVERDUE"]["target_type"]) == (8, "MEDIUM", "DELIV")
    assert (sig["DELIVERABLE_MISSING"]["value"], sig["DELIVERABLE_MISSING"]["level"], sig["DELIVERABLE_MISSING"]["subject"]) == (20, "MEDIUM", "프로젝트 계획서")
    assert (sig["TRACE_GAP"]["value"], sig["TRACE_GAP"]["level"], sig["TRACE_GAP"]["target_type"]) == (10, "LOW", "REQ")
    assert sig["TRACE_GAP"]["link"].endswith("?tab=trace")
    # fixing the records clears the signals (the cache follows deliverables, phases and links)
    client.post(f"/api/projects/{pid}/links", json={"source_type": "WBS", "source_id": g["W1"], "relation_type": "IMPLEMENTS", "target_type": "REQUIREMENT",
                                                     "target_id": g["R1"]})
    client.patch(f"/api/deliverables/{d}", json={"due_date": (today + timedelta(days=3)).isoformat()})
    client.post(f"/api/projects/{pid}/deliverables", json={"title": "수행계획서", "type_id": seeded["PROJECT_PLAN"]})
    after = {s["signal_type"] for s in client.get(f"/api/projects/{pid}/risks").json()["signals"]}
    assert not {"DELIVERABLE_OVERDUE", "DELIVERABLE_MISSING", "TRACE_GAP"} & after
    db.expire_all()
    assert {r.status for r in db.scalars(select(RiskSignal).where(RiskSignal.signal_type.in_(("DELIVERABLE_OVERDUE", "TRACE_GAP"))))} == {"GONE"}


# ---- common issues -----------------------------------------------------------------------------------------


def test_common_issues_across_visible_projects(client, db, data):  # noqa: F811
    body = client.get("/api/portfolio/common-issues").json()
    grp = next(gr for gr in body["groups"] if "사양" in gr["topic"])
    assert {p["code"] for p in grp["projects"]} == {"RISK", "RDECOY"} and grp["project_count"] == 2
    assert {i["project_code"] for i in grp["items"]} == {"RISK", "RDECOY"}
    kim = user_client(db, "kim")
    from app.models import ProjectMember

    db.add(ProjectMember(project_id=data["P"].id, user_id=uid(db, "kim"), project_role="MEMBER"))
    db.commit()
    assert kim.get("/api/portfolio/common-issues").json()["groups"] == []  # sees one project only: nothing to compare
    data["Q"].status = "COMPLETED"
    db.commit()
    assert client.get("/api/portfolio/common-issues").json()["groups"] == []  # completed projects are left out
    _ = (Project, BackgroundJob)
