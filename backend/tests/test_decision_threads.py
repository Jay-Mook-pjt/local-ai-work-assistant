"""PI-5: decision certainty (wording rules first), decision threads, changes vs conflicts (scenario 5),
'a proposal is never the final decision', local-LLM suggestion only for undecidable sentences, user correction."""

from datetime import date

import pytest
from sqlalchemy import func, select

from app.ai import registry
from app.db.session import SessionLocal
from app.intelligence import decisions as svc
from app.models import AuditLog, DecisionThread, DecisionThreadItem, Meeting, MeetingMinutes, Project, ProjectDecision
from app.services import background_jobs, llm_service
from app.services.llm_service import CallStats
from tests.history_eval import _refuse_real_database

STATS = CallStats(model="fake", seconds=0.1, load_seconds=0, prompt_tokens=1, output_tokens=1, tokens_per_second=1)


def meeting(db, p, d, title, decisions):
    m = Meeting(title=title, meeting_date=d, attendees=[], agenda=[], status="COMPLETED", project_id=p.id)
    db.add(m)
    db.flush()
    db.add(MeetingMinutes(meeting_id=m.id, meeting_summary=title, open_issues=[], next_meeting_checks=[],
                          decisions=[{"content": c, "evidence": e, "timestamp": "00:05:00"} for c, e in decisions]))
    return m


@pytest.fixture
def data(db):
    _refuse_real_database(db)
    p = Project(project_code="DEC", name="결정 시나리오")
    q = Project(project_code="DEC2", name="다른 프로젝트")
    db.add_all([p, q])
    db.flush()
    m1 = meeting(db, p, date(2026, 11, 3), "1차", [
        ("운영 서버 오픈일은 11월 20일로 한다.", "운영 서버 오픈일은 11월 20일로 확정했습니다."),
        ("검수 기간은 2주로 한다.", "검수 기간은 2주로 하기로 했습니다."),
    ])
    m2 = meeting(db, p, date(2026, 11, 10), "2차", [
        ("운영 서버 오픈일은 11월 25일로 한다.", "운영 서버 오픈일은 11월 25일로 변경하기로 했습니다."),
        ("보고서 양식은 A안으로 한다.", "보고서 양식은 A안으로 하면 어떨까요?"),  # minutes made it sound final; the speaker proposed
        ("서버 증설은 예산 확정 전까지 보류한다.", ""),
    ])
    m3 = meeting(db, p, date(2026, 11, 17), "3차", [
        ("운영 서버 오픈일은 12월 3일로 한다.", "운영 서버 오픈일은 12월 3일로 하겠습니다."),  # no change wording → conflict
        ("검수 기간은 3주로 한다.", "검수 기간을 3주로 늘리는 방안도 검토해 보죠."),
        ("로그 보관 기간 90일", ""),
    ])
    meeting(db, q, date(2026, 11, 12), "다른 회의", [("운영 서버 오픈일은 10월 1일로 한다.", "운영 서버 오픈일은 10월 1일로 확정했습니다.")])
    db.commit()
    return {"P": p, "Q": q, "M": [m1, m2, m3]}


def threads(client, p, **params):
    r = client.get(f"/api/projects/{p.id}/decision-threads", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def by_topic(lst, word):
    (t,) = [t for t in lst["threads"] if word in t["topic"]]
    return t


@pytest.mark.parametrize(("text", "expected"), [
    ("운영 서버 오픈일은 11월 20일로 확정했습니다.", "CONFIRMED"),
    ("A안으로 하기로 했습니다", "CONFIRMED"),
    ("양사가 2주로 합의했습니다", "CONFIRMED"),
    ("금액 반올림 규칙은 원 단위 절사로 통일한다.", "CONFIRMED"),
    ("A안으로 하면 어떨까요?", "PROPOSED"),
    ("3주로 늘리는 방안도 검토해 보죠", "PROPOSED"),
    ("확정은 아니고 일단 11월 말로 생각하고 있습니다", "PROPOSED"),
    ("제안대로 B안으로 확정했습니다", "CONFIRMED"),  # strong confirmation beats the noun '제안'
    ("서버 증설은 예산 확정 전까지 보류한다.", "DEFERRED"),
    ("다음 회의에서 다시 결정하기로 했습니다", "DEFERRED"),
    ("테스트 계정은 3개면 충분할 듯합니다", "PROPOSED"),  # hedged: found with the real local LLM evaluation
    ("파란 계열이 낫지 않나 싶은데요", "PROPOSED"),
    ("야간 배포는 좀 더 이야기해 봐야 할 것 같아요", "PROPOSED"),
    ("백업은 매일 돌리는 걸로 정리됐습니다", "CONFIRMED"),
    ("그라파나로 갑니다. 이건 정리된 걸로 할게요", "CONFIRMED"),
    ("TSD를 사용하고, TSI는 별도로 신청해야 한다는 점이 결정되었다.", "CONFIRMED"),  # seen on a copy of the real data
    ("사용 횟수를 100회로 결정했습니다", "CONFIRMED"),
    ("이 부분은 결정이 필요합니다", "PROPOSED"),  # an open decision, not a decided one
    ("로그 보관 기간 90일", "UNKNOWN"),
    ("", "UNKNOWN"),
])
def test_classify(text, expected):
    assert svc.classify(text)[0] == expected


def test_scenario5_threads_changes_and_conflict(client, db, data):
    before = [(d.id, d.status, d.decision_content) for d in db.scalars(select(ProjectDecision))]
    lst = threads(client, data["P"])
    assert len(lst["threads"]) == 5 and lst["counts"] == {"CONFLICT": 1, "UNSETTLED": 2, "PROPOSED": 1, "DEFERRED": 1}
    t = by_topic(lst, "오픈일")
    assert t["state"] == "CONFLICT" and t["state_label"] == "충돌" and t["item_count"] == 3 and t["change_count"] == 1
    assert [e["kind"] for e in t["events"]] == ["CHANGE", "CONFLICT"]
    assert t["events"][0]["what"] == ["날짜"] and "변경하기로" in t["events"][0]["reason"]
    assert t["current"] == "운영 서버 오픈일은 12월 3일로 한다." and "변경한다는 표현이 없" in t["needs"][0]
    assert all(i["certainty"] == "CONFIRMED" for i in t["items"]) and t["items"][0]["values"]["date"] == ["11/20"]
    assert not any("10월 1일" in i["content"] for i in t["items"])  # other project never joins
    assert lst["threads"][0]["id"] == t["id"]  # conflicts first
    # the records themselves are untouched
    assert [(d.id, d.status, d.decision_content) for d in db.scalars(select(ProjectDecision))] == before


def test_proposal_is_never_the_final_decision(client, db, data):
    lst = threads(client, data["P"])
    a = by_topic(lst, "보고서 양식")
    assert a["state"] == "PROPOSED" and a["current"] is None and "최종 결정으로 보지 않습니다" in a["needs"][0]
    (i,) = a["items"]
    assert (i["certainty"], i["certainty_by"]) == ("PROPOSED", "RULE") and "어떨까" in i["certainty_why"]
    k = by_topic(lst, "검수 기간")
    assert k["state"] == "UNSETTLED" and k["current"] == "검수 기간은 2주로 한다."  # the later 3-week talk is a proposal, not the decision
    assert "확정되지 않았습니다" in k["needs"][0]
    d = by_topic(lst, "서버 증설")
    assert d["state"] == "DEFERRED"
    rows = client.get("/api/decisions", params={"project": data["P"].id, "kind": "RECORDED"}).json()
    cert = {r["content"]: (r["certainty"], r["thread_state"]) for r in rows}
    assert cert["보고서 양식은 A안으로 한다."] == ("PROPOSED", "PROPOSED") and cert["운영 서버 오픈일은 12월 3일로 한다."] == ("CONFIRMED", "CONFLICT")


def test_approved_change_is_a_change_not_a_conflict(client, db, data):
    p = data["P"]
    m1, m2, _ = data["M"]
    d1 = ProjectDecision(project_id=p.id, meeting_id=m1.id, decision_content="API 응답 시간은 3초 이내로 한다.", status="CHANGED", review_status="CONFIRMED")
    db.add(d1)
    db.flush()
    db.add(ProjectDecision(project_id=p.id, meeting_id=m2.id, decision_content="성능 목표는 2초 이내로 낮춘다.", status="ACTIVE", review_status="CONFIRMED",
                           previous_decision_id=d1.id))  # different words: joined through the approved link
    db.add(ProjectDecision(project_id=p.id, meeting_id=m2.id, decision_content="보고서 양식은 A안으로 한다.", status="ACTIVE", review_status="PROPOSED"))  # not approved
    db.commit()
    lst = threads(client, p)
    t = by_topic(lst, "API 응답")
    assert t["state"] == "CONFIRMED" and t["change_count"] == 1 and t["events"][0]["kind"] == "CHANGE"
    assert {i["certainty_by"] for i in t["items"]} == {"APPROVED"} and t["item_count"] == 2
    assert by_topic(lst, "보고서 양식")["state"] == "PROPOSED"  # an unapproved project row does not confirm it


def test_user_correction_survives_rebuild(client, db, data):
    lst = threads(client, data["P"])
    t = by_topic(lst, "오픈일")
    last = t["items"][-1]
    r = client.patch(f"/api/decision-thread-items/{last['id']}", json={"certainty": "PROPOSED"})
    assert r.status_code == 200, r.text
    t2 = r.json()
    assert t2["state"] == "UNSETTLED" and t2["current"] == "운영 서버 오픈일은 11월 25일로 한다." and t2["events"] == [t["events"][0]]
    assert client.post(f"/api/projects/{data['P'].id}/decision-threads/rebuild").status_code == 200
    again = by_topic(threads(client, data["P"]), "오픈일")
    assert again["items"][-1]["certainty_by"] == "USER" and again["state"] == "UNSETTLED"
    assert {a.action for a in db.scalars(select(AuditLog))} >= {"DECISION_CERTAINTY", "DECISION_THREADS_REBUILD"}
    assert client.patch(f"/api/decision-thread-items/{last['id']}", json={"certainty": "MAYBE"}).status_code == 422
    # the sentence changes → the user's old judgement no longer applies
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == data["M"][2].id))
    mn.decisions = [{"content": "운영 서버 오픈일은 12월 4일로 한다.", "evidence": "12월 4일로 하겠습니다.", "timestamp": "00:05:00"}] + mn.decisions[1:]
    db.commit()
    svc.rebuild(db, data["P"].id)
    assert by_topic(threads(client, data["P"]), "오픈일")["items"][-1]["certainty_by"] == "RULE"


class FakeLLM:
    name = "fake"

    def __init__(self, answer):
        self.answer, self.calls, self.error = answer, [], None

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append(user)
        if self.error:
            raise self.error
        return schema.model_validate(self.answer(user)), STATS

    def installed_models(self):
        return []

    def unload_all(self):
        return []


def run_jobs():
    with SessionLocal() as s:
        while (j := background_jobs.claim_next(s, "t")) is not None:
            background_jobs.run(s, j)


def test_ai_suggestion_only_with_a_real_quote_and_never_confirms(client, db, data):
    fake = FakeLLM(lambda user: {"items": [{"ref": "D1", "certainty": "CONFIRMED", "quote": "보관 기간 90일"}]})
    registry.use_llm(fake)
    try:
        svc.rebuild(db, data["P"].id)
        svc.enqueue_ai_check(db, data["P"].id)
        svc.enqueue_ai_check(db, data["P"].id)  # deduplicated
        assert threads(client, data["P"])["pending_ai"] == 1
        run_jobs()
        assert len(fake.calls) == 1 and fake.calls[0].count("[D") == 1 and "로그 보관 기간 90일" in fake.calls[0]
        t = by_topic(threads(client, data["P"]), "로그 보관")
        (i,) = t["items"]
        assert (i["certainty"], i["certainty_by"]) == ("CONFIRMED", "AI") and t["state"] == "UNSETTLED" and "AI는 확정으로 추정" in t["needs"][0]
        assert threads(client, data["P"])["pending_ai"] == 0
        svc.rebuild(db, data["P"].id)  # the suggestion survives a rebuild, and nobody asks again
        svc.enqueue_ai_check(db, data["P"].id)
        run_jobs()
        assert len(fake.calls) == 1 and by_topic(threads(client, data["P"]), "로그 보관")["items"][0]["certainty_by"] == "AI"
    finally:
        registry._llm = None  # noqa: SLF001


def test_ai_quote_not_in_sentence_is_dropped_and_failure_is_reported(client, db, data):
    fake = FakeLLM(lambda user: {"items": [{"ref": "D1", "certainty": "CONFIRMED", "quote": "모두 확정했습니다"}, {"ref": "D9", "certainty": "CONFIRMED", "quote": "x"}]})
    registry.use_llm(fake)
    try:
        svc.rebuild(db, data["P"].id)
        out = svc.ai_check(db, data["P"].id, chat=fake.chat_json)
        assert out == {"asked": 1, "kept": 0}
        assert svc.ai_check(db, data["P"].id, chat=fake.chat_json) == {"asked": 0, "kept": 0}  # not asked twice
        (i,) = by_topic(threads(client, data["P"]), "로그 보관")["items"]
        assert (i["certainty"], i["certainty_by"]) == ("UNKNOWN", "RULE")
        # a failing local model fails the job (records untouched)
        p2 = data["Q"]
        meeting(db, p2, date(2026, 11, 20), "다른 회의 2", [("백업 주기 1일", "")])
        db.commit()
        svc.rebuild(db, p2.id)
        fake.error = llm_service.LLMError("Ollama에 연결할 수 없습니다")
        svc.enqueue_ai_check(db, p2.id)
        run_jobs()
        job = db.scalar(select(background_jobs.BackgroundJob).where(background_jobs.BackgroundJob.kind == svc.JOB_KIND))
        db.refresh(job)
        assert job.status == "FAILED" and "Ollama" in (job.error or "")
    finally:
        registry._llm = None  # noqa: SLF001


def test_rebuild_is_stable_and_scoped(client, db, data):
    threads(client, data["P"])
    ids = {t.id for t in db.scalars(select(DecisionThread))}
    n_items = db.scalar(select(func.count()).select_from(DecisionThreadItem))
    svc.rebuild(db, data["P"].id)
    assert {t.id for t in db.scalars(select(DecisionThread))} == ids and db.scalar(select(func.count()).select_from(DecisionThreadItem)) == n_items
    assert threads(client, data["Q"])["counts"] == {"CONFIRMED": 1}
    assert threads(client, data["P"], state="CONFLICT")["threads"][0]["state"] == "CONFLICT"
    assert len(threads(client, data["P"], q="검수")["threads"]) == 1
    assert client.get(f"/api/projects/{'0' * 32}/decision-threads").status_code == 404
    t = db.scalar(select(DecisionThread).where(DecisionThread.project_id == data["P"].id))
    assert client.get(f"/api/decision-threads/{t.id}").json()["id"] == t.id


def test_auth(anon, data):
    assert anon.get(f"/api/projects/{data['P'].id}/decision-threads").status_code == 401


def test_deferred_after_confirmed_and_removed_sentences(client, db, data):
    p = data["P"]
    meeting(db, p, date(2026, 11, 24), "4차", [("배포 주기는 다음 회의에서 다시 정하기로 했습니다.", "")])
    m0 = meeting(db, p, date(2026, 11, 1), "0차", [("배포 주기는 2주로 확정했습니다.", "")])
    db.commit()
    t = by_topic(threads(client, p), "배포 주기")
    assert [i["certainty"] for i in t["items"]] == ["CONFIRMED", "DEFERRED"] and t["state"] == "UNSETTLED" and "보류" in t["needs"][0]
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == data["M"][2].id))
    mn.decisions = mn.decisions[:1]  # the 3rd meeting's other two sentences were removed from the minutes
    db.commit()
    svc.rebuild(db, p.id)
    after = threads(client, p)
    assert by_topic(after, "검수 기간")["item_count"] == 1 and not [x for x in after["threads"] if "로그 보관" in x["topic"]]
    assert not db.scalar(select(DecisionThreadItem).where(DecisionThreadItem.content == "검수 기간은 3주로 한다."))
    assert m0.id


def test_short_decisions_with_one_subject_word_are_compared(db):
    """PI-9 (found by the real-LLM E2E): '앱 출시일은 12월 10일로 확정합니다' vs '… 12월 17일로 확정합니다' has a single content word.
    Identical subjects still form one thread (CONFLICT without a change word); a different subject does not."""
    from datetime import date

    from app.intelligence import decisions, rules
    from app.models import DecisionThread, Project
    from tests.test_continuity_rules import meeting

    assert rules.same_topic("앱 출시일은 12월 10일로 확정합니다.", "앱 출시일은 12월 17일로 확정합니다.")
    assert not rules.same_topic("출시일은 12월 10일로 한다", "출시일 공지는 12월 3일로 한다")
    assert not rules.same_topic("출시일은 12월 10일로 한다", "결제 모듈은 외부 업체로 한다")  # '한다' alone is not a subject
    p = Project(project_code="SHORT", name="짧은 결정")
    db.add(p)
    db.flush()
    meeting(db, p, date(2026, 11, 4), "1차", decisions=["앱 출시일은 12월 10일로 확정합니다."])
    meeting(db, p, date(2026, 11, 11), "2차", decisions=["앱 출시일은 12월 17일로 확정합니다.", "결제 모듈은 외부 업체 솔루션을 쓰기로 결정했습니다."])
    db.commit()
    decisions.rebuild(db, p.id)
    states = sorted(t.state for t in db.query(DecisionThread).filter_by(project_id=p.id, active=True))
    assert states == ["CONFIRMED", "CONFLICT"]
