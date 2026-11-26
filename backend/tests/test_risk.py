"""PI-7: risk signals — the seven rules, their thresholds (boundaries), '판단 보류' when evidence is short,
sync (GONE / DISMISSED), settings, the checked LLM summary, project scope, and that nothing is changed."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.intelligence import risk, rules
from app.models import ActionItem, AuditLog, BackgroundJob, Meeting, MeetingMinutes, Project, ProjectDecision, ProjectIssue, RiskSignal, TaskMention
from tests.history_eval import _refuse_real_database
from tests.test_continuity_rules import meeting
from tests.test_knowledge import run_jobs

T = date.today()
D0 = T - timedelta(days=23)  # first meeting: 23 days ago


@pytest.fixture
def data(db):
    _refuse_real_database(db)
    p = Project(project_code="RISK", name="위험 프로젝트")
    q = Project(project_code="RDECOY", name="다른 프로젝트")
    db.add_all([p, q])
    db.flush()
    m1, (t1, u1) = meeting(db, p, D0, "1차", tasks=[("약관 원본 텍스트 수급", "박정우", "11월 20일", "PENDING", None),
                                                     ("테스트 계정 발급 요청", "미확인", "미확인", "PENDING", None)],
                           decisions=["운영 서버 오픈일은 11월 20일로 한다."], issues=["테스트 서버 사양이 부족하다."])
    m2, (t2,) = meeting(db, p, D0 + timedelta(days=7), "2차", tasks=[("약관 원본 텍스트 수급", "박정우", "11월 25일", "IN_PROGRESS", t1.id)],
                        decisions=["운영 서버 오픈일은 11월 25일로 변경한다."], issues=["테스트 서버 사양 부족"])
    m3, (t3,) = meeting(db, p, D0 + timedelta(days=14), "3차", tasks=[("약관 원본 텍스트 수급", "박정우", "다음 주 금요일", "PENDING", t2.id)],
                        decisions=["운영 서버 오픈일은 12월 3일로 한다."], issues=["테스트 서버의 사양이 부족함"])
    fut, _ = meeting(db, p, T + timedelta(days=10), "미래", tasks=[("약관 원본 텍스트 수급", "최윤아", "12월 20일", "PENDING", t3.id)],
                     issues=["테스트 서버 사양이 부족하다."])
    meeting(db, q, D0, "다른 프로젝트 회의", tasks=[("약관 원본 텍스트 수급", "미확인", "미확인", "PENDING", None)], issues=["테스트 서버 사양이 부족하다."])
    db.commit()
    rules.sync_project(db, p.id)
    rules.sync_project(db, q.id)
    return {"P": p, "Q": q, "M": [m1, m2, m3], "FUT": fut, "T": [t1, t2, t3], "U": u1}


def found(db, pid, today=T):
    sigs, facts = risk.detect(db, pid, today)
    return {(s.type, s.target_ref): (s, lv) for s, lv in sigs}, facts


def by_type(db, pid, today=T):
    sigs, facts = risk.detect(db, pid, today)
    out: dict[str, list] = {}
    for s, lv in sigs:
        out.setdefault(s.type, []).append((s, lv))
    return out, facts


def test_scenario_signals_levels_and_evidence(db, data):
    t1, t2, t3 = data["T"]
    sig, facts = by_type(db, data["P"].id)
    assert facts["judged"] and facts["meetings_held"] == 3  # the future meeting is not counted
    assert sorted(sig) == ["CONFLICTING_REQUIREMENT", "LONG_OPEN", "NO_ASSIGNEE", "REPEATED_DELAY", "REPEATED_ISSUE", "REPEATED_RESCHEDULE"]
    long_open = {s.target_ref: (s, lv) for s, lv in sig["LONG_OPEN"]}
    s, lv = long_open[t1.id]  # one signal for the whole chain t1→t2→t3, counted from the first meeting
    assert (s.value, lv, s.metrics["meetings"]) == (23, "LOW", 3) and [e["meeting_id"] for e in s.evidence] == [m.id for m in data["M"]]
    assert s.link == f"/meetings/{data['M'][2].id}" and s.subject == t3.task
    ((na, lv),) = sig["NO_ASSIGNEE"]
    assert (na.target_ref, na.value, lv) == (data["U"].id, 23, "HIGH")
    ((rd, lv),) = sig["REPEATED_DELAY"]
    assert (rd.value, lv) == (3, "LOW")  # the future meeting's '4회' finding is ignored
    ((ri, lv),) = sig["REPEATED_ISSUE"]
    assert (ri.value, lv) == (3, "MEDIUM") and len(ri.evidence) == 3 and ri.evidence[0]["meeting_id"] == data["M"][0].id
    ((rs, lv),) = sig["REPEATED_RESCHEDULE"]
    assert (rs.value, lv, rs.metrics["confirmed_changes"], rs.metrics["unsure_changes"]) == (2, "UNDETERMINED", 1, 1)
    assert "상대 표현" in rs.undetermined  # one real date change + one relative deadline: not enough to give a level
    ((cf, lv),) = sig["CONFLICTING_REQUIREMENT"]
    assert (cf.value, lv, cf.target_type) == (9, "MEDIUM", "DECISION") and "12월 3일" in cf.evidence[-1]["text"]


def test_other_project_never_mixed_in(db, data):
    sig, facts = by_type(db, data["Q"].id)
    assert not facts["judged"] and facts["meetings_held"] == 1
    refs = {s.target_ref for v in by_type(db, data["P"].id)[0].values() for s, _ in v}
    q_tasks = set(db.scalars(select(ActionItem.id).where(ActionItem.project_id == data["Q"].id)))
    assert not refs & q_tasks
    assert all(e["meeting_id"] in {m.id for m in data["M"]} for v in by_type(db, data["P"].id)[0].values() for s, _ in v for e in s.evidence)


def test_not_enough_meetings_means_undetermined(db, data):
    sig, facts = by_type(db, data["Q"].id)
    ((s, lv),) = sig["NO_ASSIGNEE"]
    assert lv == "UNDETERMINED" and "1회뿐" in s.undetermined
    risk.sync(db, data["Q"].id, T)
    rows = list(db.scalars(select(RiskSignal).where(RiskSignal.project_id == data["Q"].id)))
    o = risk.overall(rows, facts)
    assert o["level"] == "UNDETERMINED" and "1회뿐" in o["reason"]


@pytest.mark.parametrize("value,expected", [(1, None), (2, "LOW"), (3, "MEDIUM"), (4, "HIGH"), (9, "HIGH")])
def test_level_boundaries(value, expected):
    assert risk.level_of(value, {"low": 2, "medium": 3, "high": 4}) == expected


def test_day_boundaries_long_open(db, data):
    t1 = data["T"][0]

    def lv(today):
        return {s.target_ref: l for s, l in by_type(db, data["P"].id, today)[0].get("LONG_OPEN", [])}.get(t1.id)

    assert lv(D0 + timedelta(days=13)) is None  # 13 days < 14
    assert lv(D0 + timedelta(days=14)) == "LOW"
    assert lv(D0 + timedelta(days=29)) == "LOW"
    assert lv(D0 + timedelta(days=30)) == "MEDIUM"
    assert lv(D0 + timedelta(days=60)) == "HIGH"


def test_closed_and_contradicting_records(db, data):
    t1, t2, t3 = data["T"]
    db.add(TaskMention(action_item_id=t1.id, project_id=data["P"].id, meeting_id=data["M"][2].id, meeting_date=data["M"][2].meeting_date,
                       kind="COMPLETED", status_text="완료했다고 함"))
    db.commit()
    sig, _ = by_type(db, data["P"].id)
    s, lv = next((s, lv) for s, lv in sig["LONG_OPEN"] if s.target_ref == t1.id)
    assert lv == "UNDETERMINED" and "완료로 언급" in s.undetermined  # records disagree: no level
    t3.status = "COMPLETED"
    db.commit()
    sig, _ = by_type(db, data["P"].id)
    assert t1.id not in {s.target_ref for v in sig.values() for s, _ in v}  # latest of the chain is done: no task signal for it


def test_assignee_anywhere_in_chain_counts(db, data):
    u = data["U"]
    u.assignee = "김민수"  # named in the first meeting, not repeated in the next one
    m2 = data["M"][1]
    db.add(ActionItem(meeting_id=m2.id, position=5, task=u.task, assignee="미확인", deadline="미확인", status="PENDING", project_id=data["P"].id,
                      related_action_item_id=u.id))
    db.commit()
    sig, _ = by_type(db, data["P"].id)
    assert "NO_ASSIGNEE" not in sig


def test_resolved_issue_is_not_repeated(db, data):
    m3 = data["M"][2]
    i = ProjectIssue(project_id=data["P"].id, meeting_id=m3.id, issue_title="테스트 서버의 사양이 부족함", status="OPEN", review_status="CONFIRMED")
    db.add(i)
    db.commit()
    rules.sync_project(db, data["P"].id)
    assert by_type(db, data["P"].id)[0]["REPEATED_ISSUE"][0][0].value == 3
    i.status = "RESOLVED"
    db.commit()
    assert "REPEATED_ISSUE" not in by_type(db, data["P"].id)[0]


@pytest.mark.parametrize("levels,expected", [([], "NONE"), (["LOW", "LOW"], "LOW"), (["LOW"] * 3, "MEDIUM"), (["MEDIUM"], "MEDIUM"),
                                             (["LOW", "HIGH"], "HIGH"), (["UNDETERMINED"], "UNDETERMINED"), (["UNDETERMINED", "LOW"], "LOW")])
def test_overall_level(levels, expected):
    rows = [RiskSignal(level=lv, status="OPEN") for lv in levels] + [RiskSignal(level="HIGH", status="DISMISSED"), RiskSignal(level="HIGH", status="GONE")]
    o = risk.overall(rows, {"judged": True, "meetings_held": 3, "min_meetings": 2})
    assert o["level"] == expected and o["label"] == risk.LEVEL_LABEL[expected]


def test_long_undecided_issue_and_decision(db, data):
    m1 = data["M"][0]
    i = ProjectIssue(project_id=data["P"].id, meeting_id=m1.id, issue_title="개인정보 마스킹 범위 미정", status="OPEN", review_status="CONFIRMED", evidence="범위 미정")
    j = ProjectIssue(project_id=data["P"].id, meeting_id=m1.id, issue_title="해결된 이슈", status="RESOLVED", review_status="CONFIRMED")
    k = ProjectIssue(project_id=data["P"].id, meeting_id=m1.id, issue_title="상태 모름", status="UNKNOWN", review_status="CONFIRMED")
    pend = ProjectIssue(project_id=data["P"].id, meeting_id=m1.id, issue_title="승인 전 이슈", status="OPEN", review_status="PENDING")
    db.add_all([i, j, k, pend])
    db.commit()
    sig, _ = by_type(db, data["P"].id)
    und = {s.target_ref: (s, lv) for s, lv in sig["LONG_UNDECIDED"]}
    assert und[i.id][1] == "LOW" and und[i.id][0].value == 23
    assert j.id not in und and pend.id not in und
    assert und[k.id][1] == "UNDETERMINED"
    # a decision that was only proposed
    meeting(db, data["P"], D0 + timedelta(days=1), "검토 회의", decisions=["배치 서버 이중화를 검토해 보면 좋겠습니다."])
    db.commit()
    sig, _ = by_type(db, data["P"].id)
    dec = [(s, lv) for s, lv in sig["LONG_UNDECIDED"] if s.target_type == "DECISION"]
    assert len(dec) == 1 and dec[0][0].value == 22 and dec[0][0].metrics["state"] == "PROPOSED" and dec[0][1] == "LOW"


def test_sync_gone_dismiss_and_reopen(db, data, client):
    pid = data["P"].id
    risk.sync(db, pid, T)
    lo = db.scalar(select(RiskSignal).where(RiskSignal.project_id == pid, RiskSignal.signal_type == "LONG_OPEN", RiskSignal.target_ref == data["T"][0].id))
    first = lo.first_seen
    r = client.patch(f"/api/risk-signals/{lo.id}", json={"status": "DISMISSED"})
    assert r.status_code == 200 and r.json()["status"] == "DISMISSED"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "RISK_SIGNAL_STATUS", AuditLog.target_id == lo.id))
    db.expire_all()  # the request used its own session
    risk.sync(db, pid, T + timedelta(days=1))
    db.refresh(lo)
    assert lo.status == "DISMISSED" and lo.first_seen == first  # same level: the user's answer stays
    risk.sync(db, pid, D0 + timedelta(days=30))  # LOW → MEDIUM: shown again
    db.refresh(lo)
    assert (lo.status, lo.level) == ("OPEN", "MEDIUM")
    data["T"][2].status = "COMPLETED"
    db.commit()
    risk.sync(db, pid, D0 + timedelta(days=30))
    db.refresh(lo)
    assert lo.status == "GONE"  # never deleted
    assert client.patch(f"/api/risk-signals/{lo.id}", json={"status": "DISMISSED"}).status_code == 409
    assert client.patch(f"/api/risk-signals/{lo.id}", json={"status": "GONE"}).status_code == 422


def test_records_are_never_changed(db, data):
    def snap():
        return ([(a.id, a.assignee, a.deadline, a.status, a.due_date) for a in db.scalars(select(ActionItem).order_by(ActionItem.id))],
                [(i.id, i.status) for i in db.scalars(select(ProjectIssue))], [(d.id, d.status) for d in db.scalars(select(ProjectDecision))],
                [(m.id, m.decisions, m.open_issues) for m in db.scalars(select(MeetingMinutes).order_by(MeetingMinutes.meeting_id))])

    before = snap()
    risk.sync(db, data["P"].id, T)
    risk.sync(db, data["P"].id, T + timedelta(days=40))
    assert snap() == before


def test_api_list_and_cache(client, db, data):
    pid = data["P"].id
    r = client.get(f"/api/projects/{pid}/risks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["judged"] and body["overall"]["level"] == "HIGH" and "높음" in body["overall"]["reason"] and "판단 보류" in body["overall"]["reason"]
    levels = [s["level"] for s in body["signals"]]
    assert levels == sorted(levels, key=lambda x: {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "UNDETERMINED": 3}[x])  # worst first
    s = next(s for s in body["signals"] if s["signal_type"] == "REPEATED_ISSUE")
    assert (s["value"], s["unit"], s["threshold"], s["type_label"]) == (3, "회", {"low": 2, "medium": 3, "high": 4}, "동일 이슈 반복")
    assert s["evidence"][0]["meeting_title"] == "1차"
    assert client.get(f"/api/projects/{pid}/risks", params={"type": "NO_ASSIGNEE"}).json()["signals"][0]["signal_type"] == "NO_ASSIGNEE"
    n = db.scalar(select(func.count()).select_from(RiskSignal))
    client.get(f"/api/projects/{pid}/risks")
    assert db.scalar(select(func.count()).select_from(RiskSignal)) == n
    assert client.get("/api/projects/" + "0" * 32 + "/risks").status_code == 404


def test_thresholds_settings(client, db, data):
    pid = data["P"].id
    r = client.get("/api/settings/risk").json()
    assert r["values"] == r["defaults"] and r["labels"]["LONG_OPEN"] == "장기 미완료"
    bad = [{"LONG_OPEN": {"low": 30, "medium": 14, "high": 60}}, {"REPEATED_ISSUE": {"low": 1, "medium": 3, "high": 4}},
           {"LONG_OPEN": {"low": -1, "medium": 14, "high": 60}}, {"min_meetings": 0}, {"UNKNOWN": {}}, {"LONG_OPEN": {"low": 1, "medium": 2, "high": 999}}]
    for b in bad:
        assert client.put("/api/settings/risk", json=b).status_code == 422, b
    assert client.get(f"/api/projects/{pid}/risks").json()["overall"]["level"] == "HIGH"
    r = client.put("/api/settings/risk", json={"NO_ASSIGNEE": {"enabled": False, "low": 0, "medium": 7, "high": 14},
                                                "CONFLICTING_REQUIREMENT": {"low": 0, "medium": 30, "high": 60}})
    assert r.status_code == 200 and r.json()["values"]["NO_ASSIGNEE"]["enabled"] is False
    body = client.get(f"/api/projects/{pid}/risks").json()  # the cached result is not reused after a settings change
    assert "NO_ASSIGNEE" not in body["counts"] and body["overall"]["level"] == "MEDIUM"  # HIGH came from the disabled signal
    assert next(x for x in body["signals"] if x["signal_type"] == "CONFLICTING_REQUIREMENT")["level"] == "LOW"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "SETTINGS_UPDATE", AuditLog.target_id == risk.SETTING))
    # the PI-3 repeated-unfinished rule uses the same value
    assert client.put("/api/settings/risk", json={"REPEATED_DELAY": {"low": 4, "medium": 5, "high": 6}}).status_code == 200
    assert "REPEATED_DELAY" not in client.get(f"/api/projects/{pid}/risks").json()["counts"]
    assert not rules_rows(db, data["M"][2], "DELAYED")
    client.put("/api/settings/risk", json={"REPEATED_DELAY": {"low": 3, "medium": 4, "high": 5}})
    assert rules_rows(db, data["M"][2], "DELAYED")
    r = client.put("/api/settings/risk", json={"min_meetings": 4})
    assert client.get(f"/api/projects/{pid}/risks").json()["overall"]["level"] == "UNDETERMINED"


def rules_rows(db, m, ftype):
    from app.models import ContinuityFinding

    return list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == m.id, ContinuityFinding.origin == "RULE",
                                                           ContinuityFinding.finding_type == ftype, ContinuityFinding.active.is_(True))))


class FakeChat:
    def __init__(self, summary, refs):
        self.summary, self.refs, self.calls = summary, refs, []

    def __call__(self, *, system, user, schema, model, purpose):
        self.calls.append(user)
        return schema(summary=self.summary, refs=self.refs), {}


class FakeLLM:
    name = "fake"

    def __init__(self, chat):
        self._chat = chat

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        return self._chat(system=system, user=user, schema=schema, model=model, purpose=purpose)

    def installed_models(self):
        return ["fake"]

    def unload_all(self):
        return []


@pytest.fixture
def llm():
    from app.ai import registry

    holder = {}

    def use(summary, refs):
        holder["chat"] = FakeChat(summary, refs)
        registry.use_llm(FakeLLM(holder["chat"]))
        return holder["chat"]

    yield use
    registry._llm = None  # noqa: SLF001


def test_summary_checked_and_stored(client, db, data, llm):
    pid = data["P"].id
    client.get(f"/api/projects/{pid}/risks")
    chat = llm("담당자 없이 23일이 지난 업무가 있고, 같은 이슈가 3회 회의에서 언급된 상태입니다. 담당자와 이슈 처리 방향 확인이 필요합니다. [R1]", ["R1", "R2", "R99"])
    r = client.post(f"/api/projects/{pid}/risks/summary")
    assert r.status_code == 202, r.text
    run_jobs()
    assert "<signals>" in chat.calls[0] and "[R1]" in chat.calls[0]
    body = client.get(f"/api/projects/{pid}/risks").json()
    s = body["summary"]
    assert s and "[R1]" not in s["text"] and len(s["refs"]) == 2 and not s["stale"]  # R99 is not a given signal
    assert set(s["refs"]) <= {x["id"] for x in body["signals"]}
    assert body["summary_job"]["status"] == "COMPLETED"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "RISK_SUMMARY_REQUEST"))
    # the records change → the summary is marked out of date (kept, not silently rewritten)
    data["U"].assignee = "김민수"
    db.commit()
    assert client.get(f"/api/projects/{pid}/risks").json()["summary"]["stale"] is True


@pytest.mark.parametrize("text,refs,why", [
    ("이 프로젝트는 일정이 지연될 것입니다.", ["R1"], "미래"),
    ("다음 달에는 반드시 문제가 생기겠습니다.", ["R1"], "미래"),
    ("같은 이슈가 7회 반복되었습니다.", ["R1"], "숫자"),
    ("담당자 확인이 필요합니다.", [], "근거"),
    ("", ["R1"], "비어"),
])
def test_summary_rejected(client, db, data, llm, text, refs, why):
    pid = data["P"].id
    client.get(f"/api/projects/{pid}/risks")
    llm(text, refs)
    client.post(f"/api/projects/{pid}/risks/summary")
    run_jobs()
    job = db.scalar(select(BackgroundJob).where(BackgroundJob.kind == risk.JOB_KIND))
    db.refresh(job)
    assert job.status == "FAILED" and why in job.error
    assert client.get(f"/api/projects/{pid}/risks").json()["summary"] is None


def test_summary_needs_signals(client, db, data, llm):
    llm("x", ["R1"])
    r = client.post(f"/api/projects/{data['Q'].id}/risks/summary")  # only '판단 보류' signals there
    assert r.status_code == 409 and "판단 보류" in r.json()["detail"]
