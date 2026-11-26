"""PI-3: rule checks after the analysis — assignee / schedule changes, repeated unfinished work, repeated issues,
decision changes vs conflicts. Scenario 4 (schedule change) and 6 (repeated issue) of the directive."""

from datetime import date

import pytest
from sqlalchemy import func, select

from app.intelligence import findings, rules
from app.models import ActionItem, AuditLog, ContinuityFinding, Meeting, MeetingMinutes, Project, ProjectDecision, TaskMention
from tests.history_eval import _refuse_real_database


def meeting(db, p, d, title, *, tasks=(), decisions=(), issues=()):
    m = Meeting(title=title, meeting_date=d, attendees=[], agenda=[], status="COMPLETED", project_id=p.id)
    db.add(m)
    db.flush()
    db.add(MeetingMinutes(meeting_id=m.id, meeting_summary=title, decisions=[{"content": c, "evidence": c, "timestamp": "00:05:00"} for c in decisions],
                          open_issues=list(issues), next_meeting_checks=[]))
    out = []
    for i, (task, who, deadline, status, rel) in enumerate(tasks):
        a = ActionItem(meeting_id=m.id, position=i, task=task, assignee=who, deadline=deadline, status=status, evidence=f"{task} — {who}, {deadline}",
                       timestamp="00:03:00", project_id=p.id, related_action_item_id=rel)
        db.add(a)
        db.flush()
        out.append(a)
    return m, out


@pytest.fixture
def data(db):
    _refuse_real_database(db)
    p = Project(project_code="SCHED", name="일정 변경 프로젝트")
    q = Project(project_code="DECOY2", name="다른 프로젝트")
    db.add_all([p, q])
    db.flush()
    m1, (t1,) = meeting(db, p, date(2026, 11, 3), "1차", tasks=[("약관 원본 텍스트 수급", "박정우", "11월 20일", "PENDING", None)],
                        decisions=["운영 서버 오픈일은 11월 20일로 한다."], issues=["테스트 서버 사양이 부족하다."])
    m2, (t2,) = meeting(db, p, date(2026, 11, 10), "2차", tasks=[("약관 원본 텍스트 수급", "이지은", "11월 25일", "IN_PROGRESS", t1.id)],
                        decisions=["운영 서버 오픈일은 11월 25일로 변경한다."], issues=["테스트 서버 사양 부족"])
    m3, (t3,) = meeting(db, p, date(2026, 11, 17), "3차", tasks=[("약관 원본 텍스트 수급", "이지은 대리", "다음 주 금요일", "PENDING", t2.id)],
                        decisions=["운영 서버 오픈일은 12월 3일로 한다."], issues=["테스트 서버의 사양이 부족함"])
    m4, _ = meeting(db, p, date(2026, 11, 24), "4차", decisions=["성능 테스트는 2회 실시한다.", "성능 테스트는 3회 실시한다."])
    fut, _ = meeting(db, p, date(2026, 12, 8), "미래", tasks=[("약관 원본 텍스트 수급", "최윤아", "12월 20일", "PENDING", t3.id)],
                     decisions=["운영 서버 오픈일은 12월 30일로 한다."], issues=["테스트 서버 사양이 부족하다."])
    # another project with the same words: must never be compared
    meeting(db, q, date(2026, 11, 12), "다른 프로젝트 회의", tasks=[("약관 원본 텍스트 수급", "김민수", "11월 1일", "PENDING", None)],
            decisions=["운영 서버 오픈일은 10월 1일로 한다."], issues=["테스트 서버 사양이 부족하다."])
    db.commit()
    return {"P": p, "Q": q, "M": [m1, m2, m3, m4], "FUT": fut, "T": [t1, t2, t3]}


def rows(db, m, **kw):
    q = select(ContinuityFinding).where(ContinuityFinding.meeting_id == m.id, ContinuityFinding.origin == "RULE", ContinuityFinding.active.is_(True))
    for k, v in kw.items():
        q = q.where(getattr(ContinuityFinding, k) == v)
    return list(db.scalars(q))


def kinds(db, m):
    return sorted((f.finding_type, f.aspect, f.target_type) for f in rows(db, m))


def test_scenario_rules_per_meeting(db, data):
    before = [(a.id, a.assignee, a.deadline, a.status) for a in db.scalars(select(ActionItem))]
    rules.sync_project(db, data["P"].id)
    m1, m2, m3, m4 = data["M"]
    t1, t2, t3 = data["T"]
    assert kinds(db, m1) == []
    assert kinds(db, m2) == sorted([("CHANGED", "ASSIGNEE", "TASK"), ("CHANGED", "SCHEDULE", "TASK"), ("CONTINUED", "MENTION", "ISSUE"),
                                    ("CHANGED", "SCHEDULE", "DECISION")])
    (a,) = rows(db, m2, aspect="ASSIGNEE")
    assert (a.before, a.after, a.target_ref, a.ref_meeting_id) == ("박정우", "이지은", t1.id, m1.id)
    (s,) = rows(db, m2, aspect="SCHEDULE", target_type="TASK")
    assert "11월 20일" in s.before and "11월 25일" in s.after
    (d,) = rows(db, m2, target_type="DECISION")
    assert d.before == "운영 서버 오픈일은 11월 20일로 한다." and d.after.startswith("운영 서버 오픈일은 11월 25일") and "날짜" in d.note

    assert kinds(db, m3) == sorted([("NEEDS_CONFIRMATION", "SCHEDULE", "TASK"), ("DELAYED", "MENTION", "TASK"), ("CONTINUED", "MENTION", "ISSUE"),
                                    ("CONFLICT", "REQUIREMENT", "DECISION")])  # "이지은 대리" == "이지은": no assignee change
    (rel,) = rows(db, m3, aspect="SCHEDULE")
    assert rel.after == "다음 주 금요일" and "날짜로 바꾸지 않았" in rel.note
    (rep,) = rows(db, m3, finding_type="DELAYED")
    assert rep.after == "3회 회의에서 미완료로 언급" and rep.target_ref == t1.id and "2026-11-03, 2026-11-10, 2026-11-17" in rep.note
    (iss,) = rows(db, m3, target_type="ISSUE")
    assert iss.after == "3번째 회의에서 다시 언급" and iss.ref_meeting_id == m1.id
    (c,) = rows(db, m3, finding_type="CONFLICT")
    assert "11월 25일" in c.before and "12월 3일" in c.after and "변경한다는 표현이 없" in c.note  # compared with the LATEST earlier decision

    (same,) = rows(db, m4)
    assert (same.finding_type, same.before, same.after) == ("CONFLICT", "성능 테스트는 2회 실시한다.", "성능 테스트는 3회 실시한다.")
    # nothing was changed on the records themselves
    assert [(a.id, a.assignee, a.deadline, a.status) for a in db.scalars(select(ActionItem))] == before
    assert db.scalar(select(func.count()).select_from(ProjectDecision)) == 0
    for f in db.scalars(select(ContinuityFinding)):  # only assignee / deadline-date changes of a task become approval proposals (PI-4)
        proposal = f.target_type == "TASK" and f.finding_type == "CHANGED" and f.aspect in ("ASSIGNEE", "SCHEDULE")
        assert (f.review_status, bool(f.proposal_key)) == (("PROPOSED", True) if proposal else ("INFO", False)), (f.aspect, f.finding_type)
    (fi,) = rows(db, data["FUT"], target_type="ISSUE")
    assert fi.after == "4번째 회의에서 다시 언급"


def test_project_scope_and_future_meetings(db, data):
    rules.sync_project(db, data["P"].id)
    rules.sync_project(db, data["Q"].id)
    q_meetings = set(db.scalars(select(Meeting.id).where(Meeting.project_id == data["Q"].id)))
    for f in db.scalars(select(ContinuityFinding).where(ContinuityFinding.project_id == data["P"].id)):
        assert f.ref_meeting_id not in q_meetings and "10월 1일" not in (f.before or "") and "11월 1일" not in (f.before or "")
    assert db.scalar(select(func.count()).select_from(ContinuityFinding).where(ContinuityFinding.project_id == data["Q"].id)) == 0
    for m in data["M"]:  # the 12-08 meeting is never an "earlier record"
        assert all(f.ref_meeting_id != data["FUT"].id and "12월 30일" not in (f.before or "") for f in rows(db, m))
    fut = kinds(db, data["FUT"])
    assert ("CHANGED", "ASSIGNEE", "TASK") in fut and ("DELAYED", "MENTION", "TASK") in fut


def test_idempotent_and_never_deleted(db, data):
    rules.sync_project(db, data["P"].id)
    n = db.scalar(select(func.count()).select_from(ContinuityFinding))
    stamps = {f.id: f.updated_at for f in db.scalars(select(ContinuityFinding))}
    rules.sync_project(db, data["P"].id)
    assert db.scalar(select(func.count()).select_from(ContinuityFinding)) == n
    assert {f.id: f.updated_at for f in db.scalars(select(ContinuityFinding))} == stamps  # unchanged rows are not touched
    t3 = data["T"][2]
    t3.deadline = "11월 25일"  # same as before → no schedule finding any more
    db.commit()
    rules.sync_rules(db, data["M"][2])
    gone = db.scalar(select(ContinuityFinding).where(ContinuityFinding.meeting_id == data["M"][2].id, ContinuityFinding.aspect == "SCHEDULE"))
    assert gone is not None and gone.active is False
    assert db.scalar(select(func.count()).select_from(ContinuityFinding)) == n


def test_completed_mention_stops_repeat_and_analysis_rows_are_separate(db, data):
    m1, m2, m3, _ = data["M"]
    t1 = data["T"][0]
    db.add(TaskMention(action_item_id=t1.id, project_id=data["P"].id, meeting_id=m2.id, kind="COMPLETED", meeting_date=m2.meeting_date))
    # the PHASE 8 analysis already proposed this decision change → no duplicate RULE row
    db.add(ContinuityFinding(project_id=data["P"].id, meeting_id=m2.id, finding_key="a1", finding_type="CHANGED", aspect="CONTENT", target_type="DECISION",
                             subject="운영 서버 오픈일은 11월 20일로 한다.", origin="ANALYSIS", review_status="PROPOSED", active=True))
    db.commit()
    rules.sync_project(db, data["P"].id)
    assert db.scalar(select(ContinuityFinding.active).where(ContinuityFinding.finding_key == "a1")) is True  # rules never touch ANALYSIS rows
    assert not rows(db, m3, finding_type="DELAYED")
    assert not rows(db, m2, target_type="DECISION")
    findings.sync_meeting(db, m2)  # no continuity stored → its ANALYSIS rows go inactive, RULE rows stay
    assert rows(db, m2) and db.scalar(select(ContinuityFinding.active).where(ContinuityFinding.finding_key == "a1")) is False
    rules.sync_rules(db, m2)
    assert db.scalar(select(ContinuityFinding.active).where(ContinuityFinding.finding_key == "a1")) is False  # rules never touch ANALYSIS rows


def test_hook_rechecks_this_and_later_meetings(db, data):
    findings.sync_safely(db, data["M"][0])  # e.g. after the first meeting was re-analysed
    assert rows(db, data["M"][2], finding_type="CONFLICT") and rows(db, data["FUT"])


def test_relative_deadline_without_known_previous_is_not_flagged(db, data):
    p = data["P"]
    m, (t,) = meeting(db, p, date(2026, 11, 30), "5차", tasks=[("보고서 초안 작성", "최윤아", "다음 주", "PENDING", None)])
    m0, (t0,) = meeting(db, p, date(2026, 11, 29), "직전", tasks=[("보고서 초안 작성", "최윤아", "미확인", "PENDING", None)])
    db.commit()
    rules.sync_rules(db, m)
    assert not rows(db, m, aspect="SCHEDULE") and not rows(db, m, aspect="ASSIGNEE")


def test_value_helpers():
    assert rules.same_topic("운영 서버 오픈일은 11월 20일로 한다.", "운영 서버 오픈일은 12월 3일로 한다.")
    assert not rules.same_topic("운영 서버 오픈일은 11월 20일로 한다.", "성능 테스트는 2회 실시한다.")
    assert rules._differs(rules._values("12월 둘째 주까지 적용"), rules._values("12월 셋째 주까지 적용")) == ["week"]  # noqa: SLF001
    assert rules._differs(rules._values("OCR을 사용한다"), rules._values("OCR을 사용하지 않는다")) == ["neg"]  # noqa: SLF001
    assert rules._differs(rules._values("11월 20일 오픈"), rules._values("2026-11-20 오픈")) == []  # noqa: SLF001


def test_api_list_filters_rescan_and_auth(client, anon, db, data):
    p = data["P"]
    r = client.post(f"/api/projects/{p.id}/findings/rescan")
    assert r.status_code == 200 and r.json()["CONFLICT"] == 3
    assert db.scalar(select(AuditLog).where(AuditLog.action == "FINDINGS_RESCAN")) is not None
    all_ = client.get(f"/api/projects/{p.id}/findings").json()
    assert all_["total"] == sum(all_["counts"].values()) == len(all_["items"])
    conf = client.get(f"/api/projects/{p.id}/findings", params={"type": "CONFLICT"}).json()
    assert conf["total"] == 3 and {i["type_label"] for i in conf["items"]} == {"충돌"} and conf["counts"] == all_["counts"]
    assert conf["items"][0]["meeting_date"] == "2026-12-08"  # newest meeting first
    sched = client.get(f"/api/projects/{p.id}/findings", params={"aspect": "SCHEDULE", "target": "TASK"}).json()
    assert {i["finding_type"] for i in sched["items"]} == {"CHANGED", "NEEDS_CONFIRMATION"} and all(i["aspect_label"] == "일정" for i in sched["items"])
    found = client.get(f"/api/projects/{p.id}/findings", params={"q": "다음 주 금요일"}).json()
    assert found["total"] == 2 and {i["aspect"] for i in found["items"]} == {"SCHEDULE", "MENTION"}  # the finding + the repeat whose evidence says it
    assert all(i["origin_label"] == "규칙" for i in found["items"])
    assert client.get(f"/api/projects/{p.id}/findings", params={"q": "%"}).json()["total"] == 0  # LIKE wildcards are literal
    m2 = data["M"][1]
    mine = client.get(f"/api/meetings/{m2.id}/findings").json()
    assert len(mine) == 4 and all(i["meeting_id"] == m2.id for i in mine) and mine[0]["ref_meeting_title"] == "1차"
    assert client.get(f"/api/projects/{data['Q'].id}/findings").json()["total"] == 0
    assert client.get(f"/api/projects/{p.id}/findings", params={"type": "BOGUS"}).status_code == 422
    assert client.get(f"/api/projects/{'0' * 32}/findings").status_code == 404
    assert anon.get(f"/api/projects/{p.id}/findings").status_code == 401
    assert anon.post(f"/api/projects/{p.id}/findings/rescan").status_code in (401, 403)


def test_edge_cases_not_flagged(db, data):
    from app.models import ProjectIssue

    p, m3 = data["P"], data["M"][2]
    # same day as the 3rd meeting: order unknown → not an "earlier" record
    meeting(db, p, m3.meeting_date, "같은 날 회의", decisions=["운영 서버 오픈일은 1월 9일로 한다."])
    # an issue that was only proposed (never approved) does not count as raised
    db.add(ProjectIssue(project_id=p.id, meeting_id=data["M"][3].id, issue_title="테스트 서버 사양이 부족하다.", review_status="PROPOSED"))
    # a deadline that is neither a date nor a relative expression
    t2 = data["T"][1]
    m5, _ = meeting(db, p, date(2026, 11, 26), "5차", tasks=[("약관 원본 텍스트 수급", "이지은", "검토 후 결정", "PENDING", t2.id)],
                    decisions=["검수 기간은 2주로 한다.", "검수 기간은 3주로 변경한다."])
    db.commit()
    rules.sync_project(db, p.id)
    assert all("1월 9일" not in (f.before or "") for f in rows(db, m3))
    (fi,) = rows(db, data["FUT"], target_type="ISSUE")
    assert fi.after == "4번째 회의에서 다시 언급"  # 1st, 2nd, 3rd + this one — the proposed issue of the 4th meeting does not count
    assert not rows(db, m5, aspect="SCHEDULE") and not rows(db, m5, finding_type="CONFLICT")
    assert not rules.same_topic("서버를 2대 증설한다", "서버 점검은 3회 한다")


def test_task_linked_to_the_first_mention_is_compared_with_the_latest(db):
    """PI-9 (found by the real-LLM E2E): the 3rd meeting's task was linked to the 1st one; its relative deadline is compared
    with the 2nd meeting's '11월 25일', not the original '11월 20일'."""
    _refuse_real_database(db)
    p = Project(project_code="LINK1", name="첫 언급 연결")
    db.add(p)
    db.flush()
    _m1, (a1,) = meeting(db, p, date(2026, 11, 2), "1차", tasks=[("약관 원본 텍스트 수급", "박정우", "11월 20일", "PENDING", None)])
    _m2, (a2,) = meeting(db, p, date(2026, 11, 9), "2차", tasks=[("약관 원본 텍스트 수급", "박정우", "11월 25일", "PENDING", a1.id)])
    m3, _ = meeting(db, p, date(2026, 11, 16), "3차", tasks=[("약관 원본 텍스트 수급", "박정우", "다음 주 금요일", "PENDING", a1.id)])
    db.commit()
    rules.sync_project(db, p.id)
    (f,) = rows(db, m3, aspect="SCHEDULE")
    assert (f.finding_type, f.before, f.target_ref) == ("NEEDS_CONFIRMATION", "11월 25일", a2.id)
