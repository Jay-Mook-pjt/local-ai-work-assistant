"""SI-K: the rules for the features from before SI-B (meetings, tasks, documents, reports, mail, AI, approvals).

User decisions (2026-11-30): a meeting / task without a project is visible to its registrant and ADMIN only (meetings
from before SI-K have no registrant → ADMIN only); every project member may send mail (after the preview, by hand)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core import access
from app.models import ActionItem, ApprovalRequest, Meeting, Project, Report, User
from app.services.chat import understand as u
from tests.test_si_access import uid, user_client


@pytest.fixture
def setup(client, db):
    """Project A with kim (MEMBER), lee (PL), choi (TESTER); project B with nobody but the admin."""
    a = client.post("/api/projects", json={"name": "알파 프로젝트", "project_code": "ALP"}).json()["id"]
    b = client.post("/api/projects", json={"name": "베타 프로젝트", "project_code": "BET"}).json()["id"]
    cs = {}
    for name, role in (("kim", "MEMBER"), ("lee", "PL"), ("choi", "TESTER")):
        cs[name] = user_client(db, name)
        assert client.post(f"/api/projects/{a}/members", json={"user_id": uid(db, name), "project_role": role}).status_code == 201
    cs["out"] = user_client(db, "out")
    ma = client.post("/api/meetings", json={"title": "알파 회의", "meeting_date": "2026-11-20", "project_id": a}).json()["id"]
    mb = client.post("/api/meetings", json={"title": "베타 회의", "meeting_date": "2026-11-20", "project_id": b}).json()["id"]
    return {"A": a, "B": b, "ma": ma, "mb": mb, **cs}


def _task(db, meeting_id: str, project_id: str | None, assignee: str = "김민수") -> str:
    t = ActionItem(meeting_id=meeting_id, task="보고서 정리", assignee=assignee, project_id=project_id)
    db.add(t)
    db.commit()
    return t.id


# ---- meetings without a project ------------------------------------------------------------------------------


def test_meeting_without_project_is_its_registrants_only(client, db, setup):
    kim, lee = setup["kim"], setup["lee"]
    r = kim.post("/api/meetings", json={"title": "김의 개인 회의", "meeting_date": "2026-11-21"})
    assert r.status_code == 201
    mine = r.json()["id"]
    assert db.get(Meeting, mine).created_by == "kim"
    assert kim.get(f"/api/meetings/{mine}").status_code == 200
    assert kim.put(f"/api/meetings/{mine}/speakers", json={"names": {}}).status_code == 200  # the registrant edits it
    r = lee.get(f"/api/meetings/{mine}")
    assert r.status_code == 404 and r.json()["detail"] == "회의를 찾을 수 없습니다."  # like a missing one
    assert lee.delete(f"/api/meetings/{mine}").status_code == 404
    assert client.get(f"/api/meetings/{mine}").status_code == 200  # ADMIN
    assert {m["id"] for m in kim.get("/api/meetings").json()} == {mine, setup["ma"]}
    assert {m["id"] for m in lee.get("/api/meetings").json()} == {setup["ma"]}
    assert {m["id"] for m in setup["out"].get("/api/meetings").json()} == set()
    assert len(client.get("/api/meetings").json()) == 3


def test_meetings_from_before_si_k_are_admin_only(client, db, setup):
    m = Meeting(title="예전 회의", meeting_date=__import__("datetime").date(2026, 10, 1))  # created_by NULL, no project
    db.add(m)
    db.commit()
    for name in ("kim", "lee", "out"):
        assert setup[name].get(f"/api/meetings/{m.id}").status_code == 404
        assert m.id not in {x["id"] for x in setup[name].get("/api/meetings").json()}
    assert client.get(f"/api/meetings/{m.id}").status_code == 200


def test_registering_and_moving_meetings_needs_the_target_project(client, db, setup):
    kim = setup["kim"]
    r = kim.post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-21", "project_id": setup["B"]})
    assert r.status_code == 404  # B is not visible to kim
    mine = kim.post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-21"}).json()["id"]
    assert kim.put(f"/api/meetings/{mine}/project", json={"project_id": setup["B"]}).status_code == 404
    assert kim.put(f"/api/meetings/{mine}/project", json={"project_id": setup["A"]}).status_code == 200  # a member registers meetings in A
    # taking a meeting out of the project hides it from the members: PM·PL or the registrant only
    assert setup["choi"].put(f"/api/meetings/{setup['ma']}/project", json={"project_id": None}).status_code == 403
    assert kim.put(f"/api/meetings/{mine}/project", json={"project_id": None}).status_code == 200  # own meeting
    assert db.get(Meeting, mine).project_id is None


def test_deleting_a_project_meeting(client, db, setup):
    own = setup["kim"].post("/api/meetings", json={"title": "x", "meeting_date": "2026-11-21", "project_id": setup["A"]}).json()["id"]
    r = setup["choi"].delete(f"/api/meetings/{own}")
    assert r.status_code == 403 and "회의 삭제" in r.json()["detail"]
    assert setup["kim"].delete(f"/api/meetings/{own}").status_code == 204  # the registrant
    assert setup["kim"].delete(f"/api/meetings/{setup['ma']}").status_code == 403  # someone else's
    assert setup["lee"].delete(f"/api/meetings/{setup['ma']}").status_code == 204  # PL


# ---- tasks -----------------------------------------------------------------------------------------------------------


def test_task_changes_pm_pl_or_its_assignee(client, db, setup):
    db.get(User, uid(db, "kim")).display_name = "김민수"
    db.commit()
    t = _task(db, setup["ma"], setup["A"], assignee="김민수")
    other = _task(db, setup["ma"], setup["A"], assignee="박정우")
    hidden = _task(db, setup["mb"], setup["B"])
    assert setup["kim"].patch(f"/api/tasks/{t}", json={"status": "IN_PROGRESS"}).status_code == 200  # own task
    r = setup["kim"].patch(f"/api/tasks/{other}", json={"status": "IN_PROGRESS"})
    assert r.status_code == 403 and "업무 수정" in r.json()["detail"]
    assert setup["lee"].patch(f"/api/tasks/{other}", json={"status": "IN_PROGRESS"}).status_code == 200  # PL
    assert setup["kim"].get(f"/api/tasks/{hidden}/history").status_code == 404
    assert setup["kim"].patch(f"/api/tasks/{hidden}", json={"status": "COMPLETED"}).status_code == 404
    assert {x["id"] for x in setup["kim"].get("/api/tasks", params={"status": "ALL"}).json()} == {t, other}
    assert {x["id"] for x in setup["kim"].get("/api/action-items").json()} == {t, other}
    assert "박정우" in setup["kim"].get("/api/tasks/assignees").json()
    assert setup["out"].get("/api/tasks/assignees").json() == []


def test_dashboard_counts_only_what_the_user_sees(client, db, setup):
    _task(db, setup["mb"], setup["B"])
    admin = client.get("/api/dashboard").json()
    kim = setup["kim"].get("/api/dashboard").json()
    out = setup["out"].get("/api/dashboard").json()
    assert (admin["total_meetings"], kim["total_meetings"], out["total_meetings"]) == (2, 1, 0)
    assert (admin["open_action_items"], kim["open_action_items"]) == (1, 0)
    assert admin["overview"]["projects"]["total"] == 2 and kim["overview"]["projects"]["total"] == 1 and out["overview"]["projects"]["total"] == 0
    assert [p["id"] for p in kim["overview"]["project_progress"]] == [setup["A"]]
    assert out["recent_meetings"] == [] and out["overview"]["open_tasks"] == 0


def test_decisions_and_issues_lists_follow_the_projects(client, db, setup):
    from app.models import ProjectDecision, ProjectIssue

    db.add_all([ProjectDecision(project_id=setup["B"], decision_content="베타 결정", review_status="CONFIRMED"),
                ProjectIssue(project_id=setup["B"], issue_title="베타 이슈", review_status="CONFIRMED")])
    db.commit()
    assert any(d["content"] == "베타 결정" for d in client.get("/api/decisions").json())
    assert not any(d["content"] == "베타 결정" for d in setup["kim"].get("/api/decisions").json())
    assert not any(i["content"] == "베타 이슈" for i in setup["kim"].get("/api/issues").json())


# ---- reports ------------------------------------------------------------------------------------------------------------


def test_reports_pm_pl_create_pm_finalizes(client, db, setup):
    r = setup["kim"].post("/api/reports", json={"kind": "PROJECT", "project_id": setup["A"]})
    assert r.status_code == 403 and "보고서 작성" in r.json()["detail"]
    r = setup["lee"].post("/api/reports", json={"kind": "PROJECT", "project_id": setup["A"]})
    assert r.status_code == 202
    rid = r.json()["id"]
    assert setup["kim"].get(f"/api/reports/{rid}").status_code == 200  # members read it
    assert setup["out"].get(f"/api/reports/{rid}").status_code == 404
    r = setup["lee"].post(f"/api/reports/{rid}/finalize")
    assert r.status_code == 403 and "보고서 확정" in r.json()["detail"]
    assert setup["lee"].delete(f"/api/reports/{rid}").status_code == 403
    assert setup["lee"].post("/api/reports", json={"kind": "PROJECT", "project_id": setup["B"]}).status_code == 404


def test_all_projects_report_of_a_non_admin_covers_only_their_projects(client, db, setup):
    r = setup["lee"].post("/api/reports", json={"kind": "WEEKLY"})  # "all projects"
    assert r.status_code == 202, r.text
    rep = db.get(Report, r.json()["id"])
    assert rep.project_id == setup["A"] and rep.project_ids is None  # one project → stored as that project
    assert setup["kim"].post("/api/reports", json={"kind": "WEEKLY"}).status_code == 403  # no project where kim may report
    assert client.post("/api/reports", json={"kind": "WEEKLY"}).json()["project_id"] is None  # ADMIN: every project, as before


def test_report_spanning_a_hidden_project_is_not_listed(client, db, setup):
    both = client.post("/api/reports", json={"kind": "WEEKLY", "project_ids": [setup["A"], setup["B"]]}).json()["id"]
    alpha = client.post("/api/reports", json={"kind": "PROJECT", "project_id": setup["A"]}).json()["id"]
    every = client.post("/api/reports", json={"kind": "WEEKLY"}).json()["id"]
    ids = {x["id"] for x in setup["kim"].get("/api/reports").json()}
    assert ids == {alpha}
    for rid in (both, every):
        assert setup["kim"].get(f"/api/reports/{rid}").status_code == 404
        assert setup["kim"].get(f"/api/reports/{rid}/export").status_code == 404
    assert {both, alpha, every} <= {x["id"] for x in client.get("/api/reports").json()}


# ---- documents, contacts, mail ------------------------------------------------------------------------------------------------


def test_work_documents_follow_their_project_or_uploader(client, db, setup):
    up = setup["kim"].post(f"/api/projects/{setup['A']}/documents", files={"file": ("메모.txt", "알파 내용".encode(), "text/plain")})
    assert up.status_code == 201
    d = up.json()["id"]
    hb = client.post(f"/api/projects/{setup['B']}/documents", files={"file": ("비밀.txt", "베타 내용".encode(), "text/plain")}).json()["id"]
    assert {x["id"] for x in setup["kim"].get("/api/knowledge-documents").json()} == {d}
    assert setup["kim"].get(f"/api/knowledge-documents/{hb}/download").status_code == 404
    assert setup["kim"].patch(f"/api/knowledge-documents/{d}", json={"project_id": setup["B"]}).status_code == 404  # cannot move it into B
    assert setup["choi"].delete(f"/api/knowledge-documents/{d}").status_code == 403  # not the uploader, not PM·PL
    assert setup["kim"].delete(f"/api/knowledge-documents/{d}").status_code == 204  # the uploader
    r = setup["kim"].post("/api/search", json={"project_id": setup["B"], "query": "베타"})
    assert r.status_code == 404
    assert setup["kim"].get("/api/knowledge/semantic", params={"project_id": setup["B"]}).status_code == 404


def test_contacts(client, db, setup):
    r = setup["kim"].post("/api/contacts", json={"name": "개인 연락처", "email": "me@example.com"})
    assert r.status_code == 201
    own = r.json()["id"]
    assert setup["kim"].post("/api/contacts", json={"name": "x", "email": "a@example.com", "project_id": setup["A"]}).status_code == 403  # MEMBER
    proj = setup["lee"].post("/api/contacts", json={"name": "고객 담당", "email": "c@example.com", "project_id": setup["A"]}).json()["id"]
    hid = client.post("/api/contacts", json={"name": "베타 고객", "email": "b@example.com", "project_id": setup["B"]}).json()["id"]
    assert {c["id"] for c in setup["kim"].get("/api/contacts").json()} == {own, proj}
    assert {c["id"] for c in setup["lee"].get("/api/contacts").json()} == {proj}
    assert setup["lee"].put(f"/api/contacts/{own}", json={"name": "y", "email": "me@example.com"}).status_code == 404
    assert setup["lee"].delete(f"/api/contacts/{hid}").status_code == 404
    assert setup["lee"].put(f"/api/contacts/{proj}", json={"name": "y", "email": "c@example.com", "project_id": setup["B"]}).status_code == 404


def test_every_member_may_prepare_mail_but_not_for_hidden_projects(client, db, setup):
    r = setup["choi"].post("/api/outbound/draft", json={"kind": "PROJECT_STATUS", "project_id": setup["A"]})
    assert r.status_code == 200, r.text  # TESTER: mail.send (user decision: every member)
    assert setup["choi"].post("/api/outbound/draft", json={"kind": "PROJECT_STATUS", "project_id": setup["B"]}).status_code == 404
    assert setup["out"].get(f"/api/meetings/{setup['mb']}/email/draft").status_code == 404
    assert setup["out"].get("/api/emails/history").json() == []


# ---- AI assistant scope -----------------------------------------------------------------------------------------------------------


def test_chat_scope_reads_only_visible_projects(client, db, setup):
    allowed = access.visible_project_ids(db, db.get(User, uid(db, "kim")))
    assert allowed == {setup["A"]}
    s = u.scope(db, "베타 프로젝트 이번 주 업무 알려줘", None, allowed)  # names a project kim cannot see
    assert [p.id for p in s.projects] == [setup["A"]] and s.how == "ALL"  # treated as if it did not exist
    s = u.scope(db, "이번 주 업무 알려줘", None, allowed)
    assert [p.id for p in s.projects] == [setup["A"]]
    assert {p.id for p in u.scope(db, "이번 주 업무 알려줘", None, None).projects} == {setup["A"], setup["B"]}  # ADMIN, as before
    s = u.scope(db, "업무 알려줘", setup["B"], allowed)
    assert s.projects == [] and s.foreign_only


def test_chat_session_on_a_hidden_project_is_refused(client, db, setup):
    assert setup["kim"].post("/api/chat/sessions", json={"project_id": setup["B"]}).status_code == 404
    sid = setup["kim"].post("/api/chat/sessions", json={"project_id": setup["A"]}).json()["id"]
    assert setup["kim"].patch(f"/api/chat/sessions/{sid}", json={"project_id": setup["B"]}).status_code == 404


def test_chat_answer_when_the_session_project_became_invisible(client, db, setup):
    from app.agents import chat_orchestrator as orch

    r = orch.answer(db, "이번 주 업무 알려줘", session_project_id=setup["B"], allowed={setup["A"]}, chat=lambda **_: pytest.fail("no LLM call"))
    assert r.insufficient and "볼 권한이 없습니다" in r.content
    r = orch.answer(db, "이번 주 업무 알려줘", allowed=set(), chat=lambda **_: pytest.fail("no LLM call"))
    assert r.insufficient and "볼 수 있는 프로젝트가 없습니다" in r.content


# ---- approvals ---------------------------------------------------------------------------------------------------------------------


def test_approval_without_project_belongs_to_its_meetings_registrant(client, db, setup):
    loose = setup["kim"].post("/api/meetings", json={"title": "개인", "meeting_date": "2026-11-21"}).json()["id"]
    req = ApprovalRequest(kind="REQ_CANDIDATE", title="후보", proposed={}, target_type="meeting", target_id=loose, requested_by="ai")
    other = ApprovalRequest(kind="REQ_CANDIDATE", title="남의 후보", proposed={}, requested_by="ai")
    db.add_all([req, other])
    db.commit()
    assert {r["id"] for r in setup["kim"].get("/api/approvals").json()} == {req.id}
    assert setup["lee"].get("/api/approvals").json() == []
    assert setup["lee"].post(f"/api/approvals/{req.id}/reject", json={}).status_code == 404
    assert setup["kim"].post(f"/api/approvals/{other.id}/reject", json={}).status_code == 404
    assert setup["kim"].post(f"/api/approvals/{req.id}/reject", json={}).status_code == 200


def test_policy_no_self_approval(client, db, setup):
    from app.services import admin

    rid = client.post(f"/api/projects/{setup['A']}/requirements", json={"title": "로그인"}).json()["id"]
    assert client.post(f"/api/requirements/{rid}/transition", json={"to": "REVIEW"}).status_code == 200
    ar = client.post(f"/api/requirements/{rid}/request-approval", json={})
    assert ar.status_code in (200, 201), ar.text
    req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.target_id == rid))
    admin.set_policy(db, {"no_self_approval": True})
    r = client.post(f"/api/approvals/{req.id}/approve", json={})
    assert r.status_code == 403 and "자기 요청" in r.json()["detail"]
    assert setup["lee"].post(f"/api/approvals/{req.id}/approve", json={}).status_code == 200  # another approver (PL)


def test_policy_pl_requirement_approval_switch(client, db, setup):
    from app.services import admin

    lee = db.get(User, uid(db, "lee"))
    assert access.can(db, lee, "req.approve", setup["A"])
    admin.set_policy(db, {"pl_can_approve_requirements": False})
    assert not access.can(db, lee, "req.approve", setup["A"]) and access.can(db, lee, "req.edit", setup["A"])
    assert "req.approve" not in setup["lee"].get("/api/me/access", params={"project_id": setup["A"]}).json()["permissions"]


def test_broken_policy_value_falls_back_to_defaults(db):
    from app.models import AppSetting

    db.add(AppSetting(key=access.POLICY_KEY, value="{not json"))
    db.commit()
    assert access.approval_policy(db) == access.POLICY_DEFAULT
    db.get(AppSetting, access.POLICY_KEY).value = '{"no_self_approval": "yes", "other": true, "pl_can_approve_requirements": false}'
    db.commit()
    assert access.approval_policy(db) == {"pl_can_approve_requirements": False, "no_self_approval": False}


def test_mail_lists_show_only_visible_mail(client, db, setup):
    from app.models import EmailHistory, OutboundEmail

    db.add_all([EmailHistory(meeting_id=setup["mb"], subject="베타 회의록", status="SENT"),
                EmailHistory(meeting_id=setup["ma"], subject="알파 회의록", status="SENT"),
                OutboundEmail(kind="PROJECT_STATUS", subject="베타 현황", body="b", status="SENT", project_id=setup["B"], sent_by="tester"),
                OutboundEmail(kind="PROJECT_STATUS", subject="알파 현황", body="a", status="SENT", project_id=setup["A"], sent_by="tester")])
    db.commit()
    assert [e["subject"] for e in setup["kim"].get("/api/emails").json()] == ["알파 회의록"]
    assert sorted(h["subject"] for h in setup["kim"].get("/api/emails/history").json()) == ["알파 현황", "알파 회의록"]
    assert len(client.get("/api/emails/history").json()) == 4


def test_workflows_follow_their_project_or_starter(client, db, setup):
    from app.models import WorkflowExecution

    db.add_all([WorkflowExecution(workflow="meeting_followup", dedupe_key="b", created_by="tester", project_id=setup["B"], status="WAITING"),
                WorkflowExecution(workflow="meeting_followup", dedupe_key="a", created_by="tester", project_id=setup["A"], status="WAITING")])
    db.commit()
    assert [x["project_id"] for x in setup["kim"].get("/api/workflow-executions").json()] == [setup["A"]]
    r = setup["kim"].post("/api/workflows/meeting_followup/run", json={"meeting_id": setup["ma"]})
    assert r.status_code == 403  # MEMBER: workflow.run is PM·PL
    r = setup["out"].post("/api/workflows/meeting_followup/run", json={"meeting_id": setup["mb"]})
    assert r.status_code == 404
    assert setup["out"].get("/api/workflow-executions").json() == [] and setup["out"].get("/api/workflow-approvals").json() == []


def test_admin_still_sees_everything(client, db, setup):
    assert len(client.get("/api/meetings").json()) == 2
    assert {p["id"] for p in client.get("/api/projects").json()} == {setup["A"], setup["B"]}
    assert db.scalar(select(Project.id).where(Project.id == setup["B"]))
