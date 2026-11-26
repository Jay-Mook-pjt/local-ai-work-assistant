"""PHASE 8-6: continuity analysis — verified links to earlier meetings, change proposals, approval."""

import re
from datetime import date

import pytest
from sqlalchemy import select

from app.agents.llm_schemas import ChunkAnalysis, FinalMinutesWithContinuity
from app.models import ActionItem, Meeting, MeetingMinutes, MeetingRelation, Project, ProjectDecision, ProjectIssue
from app.services import llm_service, stt_service
from tests.conftest import make_meeting, upload
from tests.fakes import STATS
from worker.main import run_once

SPOKEN = [
    (3.0, "오늘은 지난 회의 후속 업무를 점검하겠습니다."),
    (10.0, "약관 원본 텍스트는 어제 받아서 반영 완료했습니다."),
    (20.0, "보고서 템플릿은 아직 작업 중입니다."),
    (30.0, "RPA 수행봇 스케줄 조정은 다음 달로 미뤘습니다."),
    (40.0, "반올림 규칙은 원 단위 절사에서 사사오입으로 바꾸기로 확정합니다."),
    (50.0, "테스트 서버 사양 문제는 증설로 해결됐습니다."),
    (60.0, "오류 항목 재검증은 이지은 대리님이 금요일까지 계속 진행해 주세요."),
]


@pytest.fixture
def world(db):
    a = Project(project_code="A", name="방카슈랑스", status="IN_PROGRESS")
    b = Project(project_code="B", name="다른", status="IN_PROGRESS")
    db.add_all([a, b])
    db.flush()
    p1 = Meeting(title="1차 회의", meeting_date=date(2026, 11, 10), agenda=["후속 업무 점검"], project_id=a.id, status="COMPLETED")
    p2 = Meeting(title="2차 회의", meeting_date=date(2026, 11, 12), agenda=["후속 업무 점검"], project_id=a.id, status="COMPLETED")
    db.add_all([p1, p2])
    db.flush()
    db.add(MeetingMinutes(meeting_id=p1.id, meeting_summary="1차 후속 업무 점검", open_issues=["보고서 담당자 미정"]))
    db.add(MeetingMinutes(meeting_id=p2.id, meeting_summary="2차 후속 업무 점검"))
    tasks = {}
    for m, t, st in ((p1, "약관 원본 텍스트 수급", "PENDING"), (p1, "보고서 템플릿 작성", "PENDING"), (p1, "오류 항목 재검증", "IN_PROGRESS"),
                     (p1, "고객사 일정 공유", "PENDING"), (p2, "RPA 수행봇 스케줄 조정", "PENDING")):
        row = ActionItem(meeting_id=m.id, task=t, assignee="김민수", deadline="미확인", status=st, project_id=a.id)
        db.add(row)
        db.flush()
        tasks[t] = row.id
    dec = ProjectDecision(project_id=a.id, meeting_id=p1.id, decision_content="금액 반올림 규칙은 원 단위 절사로 통일한다.", review_status="CONFIRMED", status="ACTIVE")
    iss = ProjectIssue(project_id=a.id, meeting_id=p1.id, issue_title="테스트 서버 사양 부족", review_status="CONFIRMED", status="OPEN")
    db.add_all([dec, iss])
    db.commit()
    return {"a": a, "b": b, "p1": p1, "p2": p2, "tasks": tasks, "dec": dec.id, "iss": iss.id}


class ContinuityLLM:
    """Final call: reads the [P#] numbers from the actual prompt and answers by text."""

    def __init__(self):
        self.calls = []
        self.extra: dict = {}

    def __call__(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append({"system": system, "user": user, "purpose": purpose})
        if schema is ChunkAnalysis:
            return ChunkAnalysis(), STATS
        block = user.split("<past_records>")[1].split("</past_records>")[0] if "<past_records>" in user else ""
        ref = {m.group(2).strip(): f"P{m.group(1)}" for m in re.finditer(r"\[P(\d+)\][^:]*?: ([^—(\n]+)", block)}

        def r(text: str) -> str:
            return next((v for k, v in ref.items() if k.startswith(text)), "P99")

        data = {
            "meeting_summary": "후속 업무 진행 상황을 점검했다.",
            "decisions": [{"content": "반올림 규칙을 사사오입으로 변경", "evidence": "반올림 규칙은 원 단위 절사에서 사사오입으로 바꾸기로 확정합니다", "timestamp": "00:00:40"}],
            "action_items": [{"task": "오류 항목 재검증", "assignee": "이지은", "deadline": "금요일", "evidence": "오류 항목 재검증은 이지은 대리님이 금요일까지 계속 진행해 주세요", "timestamp": "00:01:00"}],
            "continuity": {
                "action_updates": [
                    {"ref": r("약관 원본 텍스트 수급"), "status": "COMPLETED", "evidence": "약관 원본 텍스트는 어제 받아서 반영 완료했습니다", "timestamp": "00:00:10"},
                    # no completion words in the evidence → must not become COMPLETED
                    {"ref": r("보고서 템플릿 작성"), "status": "COMPLETED", "evidence": "보고서 템플릿은 아직 작업 중입니다", "timestamp": "00:00:20"},
                    {"ref": r("RPA 수행봇 스케줄 조정"), "status": "DELAYED", "evidence": "RPA 수행봇 스케줄 조정은 다음 달로 미뤘습니다", "timestamp": "00:00:30"},
                    # evidence that is NOT in this meeting's transcript → ignored
                    {"ref": r("고객사 일정 공유"), "status": "COMPLETED", "evidence": "고객사 일정은 이미 공유 완료했습니다", "timestamp": "00:00:59"},
                    {"ref": "P99", "status": "COMPLETED", "evidence": "약관 원본 텍스트는 어제 받아서 반영 완료했습니다", "timestamp": "00:00:10"},
                    {"ref": r("금액 반올림 규칙"), "status": "COMPLETED", "evidence": "약관 원본 텍스트는 어제 받아서 반영 완료했습니다", "timestamp": "00:00:10"},  # wrong kind
                ],
                "decision_changes": [{"ref": r("금액 반올림 규칙"), "change": "CHANGED", "new_content": "금액 반올림 규칙은 사사오입으로 한다.",
                                      "evidence": "반올림 규칙은 원 단위 절사에서 사사오입으로 바꾸기로 확정합니다", "timestamp": "00:00:40"}],
                "issue_updates": [{"ref": r("테스트 서버 사양 부족"), "status": "RESOLVED", "evidence": "테스트 서버 사양 문제는 증설로 해결됐습니다", "timestamp": "00:00:50"}],
                "next_meeting_agenda": ["보고서 템플릿 진행 확인", "알 수 없는 [P77] 안건"],
            },
        } | self.extra
        return FinalMinutesWithContinuity.model_validate(data), STATS


@pytest.fixture
def llm(monkeypatch):
    fake = ContinuityLLM()
    segs = [{"start": t, "end": t + 8, "text": x, "no_speech_prob": 0.0, "avg_logprob": -0.1, "compression_ratio": 1.1} for t, x in SPOKEN]
    monkeypatch.setattr(stt_service, "_mlx_transcribe", lambda audio, **kw: {"segments": segs})
    monkeypatch.setattr(llm_service, "chat_json", fake)
    monkeypatch.setattr(llm_service, "installed_models", lambda: ["qwen3:14b"])
    return fake


def analyse(client, media_dir, project_id):
    m = make_meeting(client, project_id=project_id, agenda=["후속 업무 점검"], meeting_date="2026-11-20")
    upload(client, m["id"], media_dir / "tone.wav", mime="audio/wav")
    assert client.post(f"/api/meetings/{m['id']}/analyze", json={}).status_code == 202
    assert run_once("w")
    assert client.get(f"/api/meetings/{m['id']}").json()["status"] == "COMPLETED"
    return m


def test_continuity_is_verified_against_this_meetings_transcript(client, media_dir, world, llm):
    m = analyse(client, media_dir, world["a"].id)
    mn = client.get(f"/api/meetings/{m['id']}/minutes").json()
    c = mn["continuity_analysis"]
    texts = lambda k: [x.get("text") or x.get("task") for x in c[k]]  # noqa: E731
    assert texts("completed_items") == ["약관 원본 텍스트 수급"]
    assert texts("delayed_items") == ["RPA 수행봇 스케줄 조정"]
    # rule 2: "아직 작업 중" is not completion; unsupported / unmentioned tasks stay unconfirmed
    assert set(texts("unconfirmed_items")) == {"보고서 템플릿 작성", "고객사 일정 공유"}
    assert all(x["status"] == "UNCONFIRMED" for x in c["unconfirmed_items"])
    notes = " ".join(mn["review_notes"])
    assert "완료" in notes and "볼 표현이 근거 문장에 없어" in notes and "근거가 이번 회의 전사문에 없어" in notes
    assert "P99" in notes and "대상이 아닙니다" in notes
    # rule 4: before/after of the changed decision
    ch = c["changed_decisions"][0]
    assert (ch["before"], ch["after"], ch["change"]) == ("금액 반올림 규칙은 원 단위 절사로 통일한다.", "금액 반올림 규칙은 사사오입으로 한다.", "CHANGED")
    assert ch["meeting_id"] == world["p1"].id and ch["timestamp"] == "00:00:40"
    assert [i["text"] for i in c["resolved_issues"]] == ["테스트 서버 사양 부족"]
    assert any(i["text"] == "보고서 담당자 미정" and i["status"] == "UNCONFIRMED" for i in c["unresolved_issues"])
    assert c["next_meeting_agenda"] == ["보고서 템플릿 진행 확인", "알 수 없는  안건"] or c["next_meeting_agenda"][0] == "보고서 템플릿 진행 확인"
    assert all("[P77]" not in x for x in c["next_meeting_agenda"])


def test_same_task_is_linked_not_duplicated(client, media_dir, world, llm):
    """Rule 5: this meeting's '오류 항목 재검증' continues the earlier task."""
    m = analyse(client, media_dir, world["a"].id)
    mn = client.get(f"/api/meetings/{m['id']}/minutes").json()
    item = next(a for a in mn["action_items"] if a["task"] == "오류 항목 재검증")
    assert item["related_action_item_id"] == world["tasks"]["오류 항목 재검증"] and item["source_meeting_id"] == world["p1"].id
    c = mn["continuity_analysis"]
    assert [x["task"] for x in c["carried_over_items"]] == ["오류 항목 재검증"] and c["new_items"] == []
    # the link survives a user edit of the minutes
    body = {k: mn[k] for k in ("meeting_summary", "discussion_items", "decisions", "open_issues", "next_meeting_checks")}
    body["action_items"] = [{**a, "deadline": "다음 주 월요일"} for a in mn["action_items"]]
    saved = client.put(f"/api/meetings/{m['id']}/minutes", json=body).json()
    assert saved["action_items"][0]["related_action_item_id"] == world["tasks"]["오류 항목 재검증"]


def test_nothing_earlier_changes_before_approval(client, media_dir, world, llm, db):
    """Tests 7 & 10: the analysis compares, but earlier tasks/decisions/issues stay as they were."""
    analyse(client, media_dir, world["a"].id)
    db.expire_all()
    assert {db.get(ActionItem, i).status for i in world["tasks"].values()} == {"PENDING", "IN_PROGRESS"}
    assert db.get(ProjectDecision, world["dec"]).status == "ACTIVE"
    assert db.get(ProjectIssue, world["iss"]).status == "OPEN"
    assert db.scalar(select(MeetingRelation.id)) is None


def test_change_proposals_apply_only_after_approval(client, media_dir, world, llm, db):
    m = analyse(client, media_dir, world["a"].id)
    url = f"/api/meetings/{m['id']}/memory-proposals"
    props = {p["kind"]: p for p in client.get(url).json()["proposals"] if p["kind"] in ("TASK_STATUS", "DECISION_CHANGE", "ISSUE_STATUS")}
    tasks = [p for p in client.get(url).json()["proposals"] if p["kind"] == "TASK_STATUS"]
    assert {(p["target"]["content"], p["before"], p["after"]) for p in tasks} == {("약관 원본 텍스트 수급", "PENDING", "COMPLETED"), ("RPA 수행봇 스케줄 조정", "PENDING", "DELAYED")}
    assert all(p["target"]["meeting_id"] in (world["p1"].id, world["p2"].id) and p["evidence"] for p in tasks)
    done = next(p for p in tasks if p["after"] == "COMPLETED")
    dec, iss = props["DECISION_CHANGE"], props["ISSUE_STATUS"]
    assert (dec["before"], dec["after"]) == ("금액 반올림 규칙은 원 단위 절사로 통일한다.", "금액 반올림 규칙은 사사오입으로 한다.")

    out = client.post(url, json={"items": [
        {"key": done["key"], "action": "accept"},
        {"key": dec["key"], "action": "accept", "content": "금액 반올림은 사사오입 (사용자 확인)"},
        {"key": iss["key"], "action": "reject"},
    ]}).json()
    left = {p["key"] for p in out["proposals"]}
    assert not {done["key"], dec["key"], iss["key"]} & left  # answered → not proposed again
    db.expire_all()
    assert db.get(ActionItem, world["tasks"]["약관 원본 텍스트 수급"]).status == "COMPLETED"
    hist = client.get(f"/api/tasks/{world['tasks']['약관 원본 텍스트 수급']}/history").json()
    assert [(h["field"], h["old_value"], h["new_value"], h["source"], h["changed_by"]) for h in hist] == [("status", "PENDING", "COMPLETED", "APPROVAL", "tester")]
    assert "약관 원본 텍스트는 어제 받아서 반영 완료했습니다" in hist[0]["evidence"]  # the meeting sentence behind the approved change
    assert db.get(ActionItem, world["tasks"]["RPA 수행봇 스케줄 조정"]).status == "PENDING"  # not approved yet
    old = db.get(ProjectDecision, world["dec"])
    new = db.scalar(select(ProjectDecision).where(ProjectDecision.previous_decision_id == old.id))
    assert old.status == "CHANGED" and new.decision_content == "금액 반올림은 사사오입 (사용자 확인)" and new.meeting_id == m["id"] and new.evidence
    assert db.get(ProjectIssue, world["iss"]).status == "OPEN"  # rejected
    rel = {(r.source_meeting_id, r.relation_type) for r in db.scalars(select(MeetingRelation))}
    assert rel == {(world["p1"].id, "PROGRESS_UPDATE"), (world["p1"].id, "RELATED_DECISION")}
    # the project tab now shows the new decision (the old one is no longer active but kept)
    confirmed = client.get(f"/api/projects/{world['a'].id}/decisions").json()["confirmed"]
    assert {(d["decision_content"], d["status"]) for d in confirmed} == {("금액 반올림은 사사오입 (사용자 확인)", "ACTIVE"), ("금액 반올림 규칙은 원 단위 절사로 통일한다.", "CHANGED")}

    # this meeting's own "new decision" proposal now duplicates the approved change → flagged
    own = next(p for p in out["proposals"] if p["kind"] == "DECISION")
    assert [x["content"] for x in own["similar_confirmed"]] == ["금액 반올림은 사사오입 (사용자 확인)"]

    # undo the decision change: the earlier decision is active again and the proposal is back
    back = client.delete(f"/api/meetings/{m['id']}/memory-records/{new.id}").json()
    db.expire_all()
    assert db.get(ProjectDecision, world["dec"]).status == "ACTIVE"
    assert dec["key"] in {p["key"] for p in back["proposals"]}


def test_change_target_must_still_be_an_earlier_meeting_of_this_project(client, media_dir, world, llm, db):
    m = analyse(client, media_dir, world["a"].id)
    url = f"/api/meetings/{m['id']}/memory-proposals"
    rpa = next(p for p in client.get(url).json()["proposals"] if p["kind"] == "TASK_STATUS" and p["after"] == "DELAYED")
    # 2차 회의 moves to another project after the analysis → its task may no longer be changed from here
    assert client.put(f"/api/meetings/{world['p2'].id}/project", json={"project_id": world["b"].id}).status_code == 200
    assert rpa["key"] not in {p["key"] for p in client.get(url).json()["proposals"]}
    assert client.post(url, json={"items": [{"key": rpa["key"], "action": "accept"}]}).status_code == 409
    db.expire_all()
    assert db.get(ActionItem, world["tasks"]["RPA 수행봇 스케줄 조정"]).status == "PENDING"


def test_minutes_only_decisions_are_analysed_but_not_changed(client, media_dir, world, llm, db):
    """A decision that only exists in old minutes (never confirmed) has no project record to change."""
    db.get(ProjectDecision, world["dec"]).review_status = "REJECTED"
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == world["p1"].id))
    mn.decisions = [{"content": "금액 반올림 규칙은 원 단위 절사로 통일한다.", "evidence": "", "timestamp": "00:01:00"}]
    db.commit()
    m = analyse(client, media_dir, world["a"].id)
    c = client.get(f"/api/meetings/{m['id']}/minutes").json()["continuity_analysis"]
    assert c["changed_decisions"][0]["source_type"] == "DECISION"
    assert not [p for p in client.get(f"/api/meetings/{m['id']}/memory-proposals").json()["proposals"] if p["kind"] == "DECISION_CHANGE"]


# ---- unit level: rule-based detection, negation, contradiction --------------------------------


def _ctx(*tasks):
    from app.agents.project_memory_agent import PastContext

    refs = {f"P{i + 1}": {"text": t, "source_type": "ACTION_ITEM", "status": "PENDING", "source_record_id": "a" * 31 + str(i), "meeting_id": "m" * 32,
                          "meeting_title": "1차", "meeting_date": "2026-11-10", "assignee": "김민수", "deadline": "미확인"} for i, t in enumerate(tasks)}
    return PastContext(block="x", refs=refs)


def _segs(*lines):
    return [stt_service.Segment(10.0 * i, 10.0 * i + 8, t, None) for i, t in enumerate(lines)]


def test_rule_based_detection_when_the_llm_is_silent():
    from app.agents import continuity_agent
    from app.schemas.meeting import MinutesUpdate

    ctx = _ctx("약관 원본 텍스트 수급", "RPA 수행봇 스케줄 조정", "보고서 템플릿 작성", "고객사 일정 공유")
    segs = _segs("약관 원본 텍스트는 지난주에 받아서 반영 완료했습니다.", "RPA 수행봇 스케줄 조정은 다음 달로 미뤘습니다.",
                 "보고서 템플릿은 아직 완료 못 했습니다.", "고객사 일정 공유 건은 취소하기로 했습니다.")
    c, _ = continuity_agent.analyze(None, ctx, segs, MinutesUpdate(meeting_summary="x"))
    names = lambda k: [x["text"] for x in c[k]]  # noqa: E731
    assert names("completed_items") == ["약관 원본 텍스트 수급"] and c["completed_items"][0]["evidence"].startswith("약관 원본 텍스트는")
    assert names("delayed_items") == ["RPA 수행봇 스케줄 조정"]
    assert names("stopped_items") == ["고객사 일정 공유"] and c["stopped_items"][0]["status"] == "CANCELLED"
    assert names("unconfirmed_items") == ["보고서 템플릿 작성"]  # negated completion: not done, not "delayed" either


def test_completion_contradicted_by_reassignment_is_not_accepted():
    from app.agents import continuity_agent
    from app.agents.llm_schemas import LLMContinuity
    from app.schemas.meeting import MinutesUpdate

    ctx = _ctx("CheckMATE 오류 재검증")
    segs = _segs("CheckMATE 오류 재검증은 완료했습니다.", "반올림 수정 버전 재검증은 이지은 대리님이 배포 다음 날까지 해 주세요.")
    llm = LLMContinuity.model_validate({"action_updates": [{"ref": "P1", "status": "COMPLETED", "evidence": "CheckMATE 오류 재검증은 완료했습니다", "timestamp": "00:00:00"}]})
    mu = MinutesUpdate(meeting_summary="x", action_items=[{"task": "CheckMATE 오류 재검증 (반올림 수정 버전)", "assignee": "이지은", "deadline": "배포 다음 날"}])
    c, notes = continuity_agent.analyze(llm, ctx, segs, mu)
    assert c["completed_items"] == [] and [x["text"] for x in c["carried_over_items"]] == ["CheckMATE 오류 재검증"]
    assert any("다시 배정되어 완료로 보지 않습니다" in n for n in notes)
    assert mu.action_items[0].related_action_item_id == ctx.refs["P1"]["source_record_id"]


def test_completion_of_a_part_does_not_close_the_whole_task():
    from app.agents import continuity_agent
    from app.agents.llm_schemas import LLMContinuity
    from app.schemas.meeting import MinutesUpdate

    ctx = _ctx("CheckMATE 오류 재검증")
    segs = _segs("날짜 형식 오류는 구분자 통일로 해결됐고 재검증도 통과했습니다.", "반올림 오류는 아직 재현이 돼서 수정 중이에요.")
    llm = LLMContinuity.model_validate({"action_updates": [{"ref": "P1", "status": "COMPLETED", "evidence": "날짜 형식 오류는 구분자 통일로 해결됐고 재검증도 통과했습니다", "timestamp": "00:00:00"}]})
    for cont in (llm, None):  # neither the LLM nor the rule-based pass may close it
        c, _ = continuity_agent.analyze(cont, ctx, segs, MinutesUpdate(meeting_summary="x"))
        assert c["completed_items"] == [] and [x["text"] for x in c["unconfirmed_items"]] == ["CheckMATE 오류 재검증"]


# ---- PHASE 8-7: what the minutes screen gets ------------------------------------------------------


def test_minutes_show_current_status_next_to_the_ai_analysis(client, media_dir, world, llm, db):
    m = analyse(client, media_dir, world["a"].id)
    get = lambda: client.get(f"/api/meetings/{m['id']}/minutes").json()["continuity_analysis"]  # noqa: E731
    c = get()
    done = c["completed_items"][0]
    assert (done["status"], done["current_status"], done["source_exists"]) == ("COMPLETED", "PENDING", True)  # AI says done, not approved yet
    url = f"/api/meetings/{m['id']}/memory-proposals"
    key = next(p["key"] for p in client.get(url).json()["proposals"] if p["kind"] == "TASK_STATUS" and p["after"] == "COMPLETED")
    client.post(url, json={"items": [{"key": key, "action": "accept"}]})
    assert get()["completed_items"][0]["current_status"] == "COMPLETED"  # now confirmed
    assert get()["changed_decisions"][0]["current_status"] == "ACTIVE"
    assert "answers" not in get()


def test_deleted_source_meeting_is_marked(client, media_dir, world, llm):
    m = analyse(client, media_dir, world["a"].id)
    assert client.delete(f"/api/meetings/{world['p2'].id}").status_code == 204
    c = client.get(f"/api/meetings/{m['id']}/minutes").json()["continuity_analysis"]
    rpa = next(x for x in c["delayed_items"] if x["text"] == "RPA 수행봇 스케줄 조정")
    assert rpa["source_exists"] is False and rpa["current_status"] is None


def test_discussion_items_linked_to_earlier_records():
    from app.agents.continuity_agent import discussion_links

    refs = [{"ref": "P1", "meeting_id": "m1", "meeting_title": "1차", "meeting_date": "2026-11-10", "source_type": "ACTION_ITEM", "text": "약관 원본 텍스트 수급"},
            {"ref": "P2", "meeting_id": "m1", "meeting_title": "1차", "meeting_date": "2026-11-10", "source_type": "SUMMARY", "text": "약관 원본 검토 요약"}]
    items = [{"topic": "약관", "content": "약관 원본 텍스트를 받아 반영했다."}, {"topic": "신규", "content": "새 화면 설계를 논의했다."},
             {"topic": "일정", "content": "이전 회의[P1]에서 정한 일정 확인"}]
    links = discussion_links(items, refs)
    assert [(x["index"], [r["ref"] for r in x["refs"]]) for x in links] == [(0, ["P1"]), (2, ["P1"])]  # summaries are not used as links


def test_display_enrichment_failure_never_breaks_minutes(client, media_dir, world, llm, monkeypatch):
    from app.agents import continuity_agent

    def boom(db, row):
        raise RuntimeError("display bug")

    monkeypatch.setattr(continuity_agent, "annotate", boom)
    m = analyse(client, media_dir, world["a"].id)  # the job still completes
    c = client.get(f"/api/meetings/{m['id']}/minutes").json()["continuity_analysis"]
    assert c["completed_items"] and "answers" not in c


def test_several_task_changes_approved_at_once(client, media_dir, world, llm, db):
    """E2E finding: two task status changes from the same earlier meeting in one approval."""
    db.get(ActionItem, world["tasks"]["RPA 수행봇 스케줄 조정"]).meeting_id = world["p1"].id  # both tasks from 1차 회의
    db.commit()
    m = analyse(client, media_dir, world["a"].id)
    url = f"/api/meetings/{m['id']}/memory-proposals"
    tasks = [p for p in client.get(url).json()["proposals"] if p["kind"] == "TASK_STATUS"]
    assert len(tasks) == 2
    r = client.post(url, json={"items": [{"key": p["key"], "action": "accept"} for p in tasks]})
    assert r.status_code == 200, r.text
    assert len(db.scalars(select(MeetingRelation).where(MeetingRelation.relation_type == "PROGRESS_UPDATE")).all()) == 1



def test_generic_sentence_is_not_evidence_for_any_task():
    """Sandbox E2E finding: every earlier task was marked IN_PROGRESS with an unrelated sentence."""
    from app.agents import continuity_agent
    from app.agents.llm_schemas import LLMContinuity
    from app.schemas.meeting import MinutesUpdate

    ctx = _ctx("약관 원본 텍스트 수급", "RPA 수행봇 스케줄 조정", "보고서 템플릿 작성")
    segs = _segs("먼저 지난 회의 후속 업무부터 점검하겠습니다.", "약관 원본 텍스트는 지난주에 받아서 반영 완료했습니다.", "RPA 수행봇 스케줄 조정은 다음 달로 미뤘습니다.")
    generic = "먼저 지난 회의 후속 업무부터 점검하겠습니다"
    llm = LLMContinuity.model_validate({"action_updates": [{"ref": f"P{i}", "status": "IN_PROGRESS", "evidence": generic, "timestamp": "00:00:00"} for i in (1, 2, 3)]})
    c, notes = continuity_agent.analyze(llm, ctx, segs, MinutesUpdate(meeting_summary="x"))
    assert c["ongoing_items"] == []
    assert [x["text"] for x in c["completed_items"]] == ["약관 원본 텍스트 수급"]  # the rule-based pass still finds the real statuses
    assert [x["text"] for x in c["delayed_items"]] == ["RPA 수행봇 스케줄 조정"]
    assert [x["text"] for x in c["unconfirmed_items"]] == ["보고서 템플릿 작성"]
    assert sum("가리키지 않아" in n for n in notes) == 3


def test_rule_based_decision_change_and_reaffirmation():
    from app.agents import continuity_agent
    from app.agents.project_memory_agent import PastContext
    from app.schemas.meeting import MinutesUpdate

    base = {"meeting_id": "m" * 32, "meeting_title": "1차", "meeting_date": "2026-11-10", "status": None}
    ctx = PastContext(block="x", refs={
        "P1": {**base, "text": "금액 반올림 규칙은 원 단위 절사로 통일한다.", "source_type": "PROJECT_DECISION", "source_record_id": "d" * 32},
        "P2": {**base, "text": "1차 검증 대상은 연금보험 3종으로 한다.", "source_type": "DECISION", "source_record_id": "minutes:x:decision:1"},
        "P3": {**base, "text": "서버 증설은 예산 확정 전까지 보류한다.", "source_type": "DECISION", "source_record_id": "minutes:x:decision:2"},
    })
    segs = _segs("반올림 규칙은 원 단위 절사에서 사사오입으로 바꾸기로 확정하겠습니다.", "검증 대상은 연금보험 3종 그대로 유지합니다.", "오늘 점심은 김밥입니다.")
    c, _ = continuity_agent.analyze(None, ctx, segs, MinutesUpdate(meeting_summary="x"))
    ch = c["changed_decisions"]
    assert [(d["ref"], d["change"]) for d in ch] == [("P1", "CHANGED")] and "사사오입" in ch[0]["after"] and ch[0]["before"].startswith("금액 반올림")
    assert [d["ref"] for d in c["reaffirmed_decisions"]] == ["P2"]  # P3 never mentioned → nothing claimed



def test_decision_label_follows_the_evidence_wording():
    """Sandbox E2E finding: the model called a change '유지' while quoting '…바꾸기로 확정'."""
    from app.agents import continuity_agent
    from app.agents.llm_schemas import LLMContinuity
    from app.agents.project_memory_agent import PastContext
    from app.schemas.meeting import MinutesUpdate

    base = {"meeting_id": "m" * 32, "meeting_title": "1차", "meeting_date": "2026-11-10", "status": None, "source_type": "PROJECT_DECISION"}
    ctx = PastContext(block="x", refs={"P1": {**base, "text": "금액 반올림 규칙은 원 단위 절사로 통일한다.", "source_record_id": "d" * 32},
                                       "P2": {**base, "text": "검증 대상은 연금보험 3종으로 한다.", "source_record_id": "e" * 32}})
    change = "반올림 규칙은 원 단위 절사에서 4452부로 바꾸기로 확정하겠습니다."
    keep = "검증 대상은 연금보험 3종으로 계속 갑니다."
    llm = LLMContinuity.model_validate({"decision_changes": [
        {"ref": "P1", "change": "REAFFIRMED", "evidence": change, "timestamp": "00:00:00"},
        {"ref": "P2", "change": "CHANGED", "new_content": "검증 대상 변경", "evidence": keep, "timestamp": "00:00:10"},
    ]})
    c, notes = continuity_agent.analyze(llm, ctx, _segs(change, keep), MinutesUpdate(meeting_summary="x"))
    assert [(d["ref"], d["change"]) for d in c["changed_decisions"]] == [("P1", "CHANGED")] and "4452부" in c["changed_decisions"][0]["after"]
    assert c["reaffirmed_decisions"] == []  # P2: '변경' without change wording is dropped (and '계속 갑니다' is not a clear '유지' cue either)
    assert any("바로잡았습니다" in n for n in notes) and any("변경을 말하는 표현이 근거 문장에 없어" in n for n in notes)


def test_long_whisper_segment_and_wrong_labels_from_the_sandbox_run():
    """Exact shape of a failing sandbox run: 4 sentences in one segment, labels contradicting the wording,
    and the model repeating the OLD decision text as the new content."""
    from app.agents import continuity_agent
    from app.agents.llm_schemas import LLMContinuity
    from app.agents.project_memory_agent import PastContext
    from app.schemas.meeting import MinutesUpdate

    base = {"meeting_id": "m" * 32, "meeting_title": "1차", "meeting_date": "2026-11-10", "assignee": "김민수", "deadline": "미확인"}
    old_rule = "금액 반올림 규칙은 원 단위 절사로 통일하겠습니다. 이건 확정입니다."
    ctx = PastContext(block="x", refs={
        "P1": {**base, "text": "약관 원본 텍스트 수급", "source_type": "ACTION_ITEM", "status": "PENDING", "source_record_id": "a" * 32},
        "P2": {**base, "text": "RPA 수행법 스케줄 조정", "source_type": "ACTION_ITEM", "status": "PENDING", "source_record_id": "b" * 32},
        "P3": {**base, "text": old_rule, "source_type": "PROJECT_DECISION", "status": "ACTIVE", "source_record_id": "c" * 32},
    })
    segs = [stt_service.Segment(0, 17, "2차 주간 회의를 시작하겠습니다. 먼저 지난 회의 후속 업무부터 점검하겠습니다. 약관 원본 텍스트는 지난주에 받아서 반영 완료했습니다. "
                                       "RPA 수행법 스케줄 조정은 고객사 사정으로 다음 달로 미뤘습니다.", None),
            stt_service.Segment(29, 37, "다음은 반올림 규칙입니다. 반올림 규칙은 원 단위 절사에서 4452로 바꾸기로 확정하겠습니다.", None)]
    rpa = "RPA 수행법 스케줄 조정은 고객사 사정으로 다음 달로 미뤘습니다."
    llm = LLMContinuity.model_validate({
        "action_updates": [{"ref": "P1", "status": "IN_PROGRESS", "evidence": rpa, "timestamp": "00:00:00"},
                           {"ref": "P2", "status": "IN_PROGRESS", "evidence": rpa, "timestamp": "00:00:00"}],
        "decision_changes": [{"ref": "P3", "change": "REAFFIRMED", "new_content": old_rule,
                              "evidence": "반올림 규칙은 원 단위 절사에서 4452로 바꾸기로 확정하겠습니다.", "timestamp": "00:00:29"}],
    })
    c, notes = continuity_agent.analyze(llm, ctx, segs, MinutesUpdate(meeting_summary="x"))
    done, late = c["completed_items"], c["delayed_items"]
    assert [x["text"] for x in done] == ["약관 원본 텍스트 수급"] and done[0]["evidence"] == "약관 원본 텍스트는 지난주에 받아서 반영 완료했습니다."
    assert [x["text"] for x in late] == ["RPA 수행법 스케줄 조정"] and late[0]["evidence"] == rpa
    assert c["ongoing_items"] == []
    ch = c["changed_decisions"]
    assert len(ch) == 1 and ch[0]["before"] == old_rule and "4452로 바꾸기로" in ch[0]["after"] and c["reaffirmed_decisions"] == []
    assert any("바로잡았습니다" in n for n in notes)
