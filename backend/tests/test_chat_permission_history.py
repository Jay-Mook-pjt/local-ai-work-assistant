"""Chat history after permissions change (role-based workspace, follow-up stage 1).

A stored answer keeps the project records it was made from (sources, and the projects its scope named). When the user
can no longer see one of those projects, the answer is withheld everywhere it is shown (session detail, AI panel) and is
never fed back to the LLM as conversation history. Policy for answers without provenance (stored before sources were
recorded): shown with a marker, but never used as follow-up context.

Scenarios: leaving a project, a role change that keeps the project, losing ai.context, switching a conversation's project,
a task whose meeting moved to another project, multi-project answers, and users who keep their permissions.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.ai import registry
from app.core import access
from app.models import ActionItem, ChatMessage, ChatSession, Meeting, MeetingMinutes, ProjectMember
from tests.test_chat import FakeChatLLM
from tests.test_si_access import uid, user_client

ALL = frozenset(access.PROJECT_ROLES)
TODAY = date.today()


@pytest.fixture
def fake():
    f = FakeChatLLM(answer="기록에 따르면 진행 중인 업무가 있습니다 [S1].")
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


def _meeting(db, pid, title, task, summary):
    m = Meeting(title=title, meeting_date=TODAY, project_id=pid, created_by="tester")
    db.add(m)
    db.flush()
    db.add(MeetingMinutes(meeting_id=m.id, meeting_summary=summary))
    t = ActionItem(meeting_id=m.id, project_id=pid, task=task, assignee="김개발", deadline="", status="IN_PROGRESS", evidence="", timestamp="")
    db.add(t)
    db.flush()
    return m, t


@pytest.fixture
def w(client, db):
    ids = {k: client.post("/api/projects", json={"name": f"{name}", "project_code": f"CH{k}"}).json()["id"]
           for k, name in (("A", "알파 결제"), ("B", "베타 청약"), ("C", "감마 비밀"))}
    kim, lee = user_client(db, "kim"), user_client(db, "lee")
    members = {}
    for n in ("kim", "lee"):
        for k in "AB":
            r = client.post(f"/api/projects/{ids[k]}/members", json={"user_id": uid(db, n), "project_role": "DEVELOPER"})
            assert r.status_code == 201
            members[(n, k)] = r.json()["id"]
    ma, ta = _meeting(db, ids["A"], "알파 회의", "알파 결제 모듈 연동", "알파 결제 모듈을 이번 주에 연동한다")
    mb, tb = _meeting(db, ids["B"], "베타 회의", "베타 청약 비밀 기능 개발", "베타 청약 비밀 기능의 일정을 논의했다")
    db.commit()
    return {**ids, "kim": kim, "lee": lee, "members": members, "ma": ma.id, "mb": mb.id, "ta": ta.id, "tb": tb.id}


FOLLOW = "그 업무 다시 알려줘"  # a follow-up that reaches the LLM (a question with no matching record gets a rule reply instead)


def _plain(answer):
    """An earlier answer as the prompt carries it: without its citation numbers (PHASE 4)."""
    from app.agents.chat_orchestrator import _plain as plain  # noqa: PLC0415

    return plain(answer)


def _follow(c, sid, fake):
    n = len(fake.calls)
    _ask(c, sid, FOLLOW)
    assert len(fake.calls) == n + 1, "the follow-up did not reach the LLM"
    return fake.calls[-1]["user"]


def _ask(c, sid, q="진행 중인 업무 알려줘"):
    r = c.post(f"/api/chat/sessions/{sid}/messages", json={"content": q})
    assert r.status_code == 202, r.text
    return c.get(f"/api/chat/sessions/{sid}").json()


def _new(c, project=None):
    return c.post("/api/chat/sessions", json={"project_id": project} if project else {}).json()["id"]


def _leave(client, w, who, k):
    assert client.delete(f"/api/projects/{w[k]}/members/{w['members'][(who, k)]}").status_code in (200, 204)


# ---- leaving a project ---------------------------------------------------------------------------------------------------------


def test_leaving_a_project_withholds_its_answers_and_keeps_them_out_of_follow_ups(client, db, w, fake):
    kim = w["kim"]
    sid = _new(kim)
    first = _ask(kim, sid)["messages"][1]
    assert first["status"] == "DONE" and {s["project_id"] for s in first["sources"]} == {w["A"], w["B"]}  # a multi-project answer
    only_a = _new(kim, w["A"])
    a_answer = _ask(kim, only_a)["messages"][1]
    assert {s["project_id"] for s in a_answer["sources"]} == {w["A"]}

    _leave(client, w, "kim", "B")
    d = kim.get(f"/api/chat/sessions/{sid}").json()
    hidden = d["messages"][1]
    assert hidden["withheld_reason"] and hidden["content"] == "" and hidden["sources"] == [] and hidden["general_knowledge"] is None
    assert not hidden["notes"] and hidden["scope"] is None
    assert "베타" not in str(hidden)
    assert d["messages"][0]["content"] == "진행 중인 업무 알려줘"  # the user's own question stays
    # the A-only conversation is untouched, links included
    kept = kim.get(f"/api/chat/sessions/{only_a}").json()["messages"][1]
    assert kept["withheld_reason"] is None and kept["content"] == a_answer["content"] and kept["sources"] == a_answer["sources"]
    # a follow-up never sees the withheld answer nor project B
    prompt = _follow(kim, sid, fake)
    assert "베타" not in prompt and "<conversation>" not in prompt


def test_a_session_fixed_to_a_left_project(client, w, fake):
    kim = w["kim"]
    sid = _new(kim, w["B"])
    _ask(kim, sid)
    _leave(client, w, "kim", "B")
    listed = {s["id"]: s for s in kim.get("/api/chat/sessions").json()}
    assert listed[sid]["project_hidden"] is True and listed[sid]["project_name"] is None
    d = kim.get(f"/api/chat/sessions/{sid}").json()
    assert d["project_hidden"] and d["project_name"] is None and d["messages"][1]["withheld_reason"]
    n = len(fake.calls)
    again = _ask(kim, sid, "업무 알려줘")["messages"][-1]
    assert again["mode"] == "RULE" and again["content"].startswith("확인 불가") and len(fake.calls) == n  # existing rule, no LLM


# ---- role change, ai.context -------------------------------------------------------------------------------------------------------


def test_role_change_that_keeps_the_project_changes_nothing(client, w, fake):
    kim = w["kim"]
    sid = _new(kim, w["B"])
    before = _ask(kim, sid)["messages"][1]
    assert client.patch(f"/api/projects/{w['B']}/members/{w['members'][('kim', 'B')]}", json={"project_role": "MEMBER"}).status_code == 200
    after = kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert after["withheld_reason"] is None and after["content"] == before["content"] and after["sources"] == before["sources"]
    assert _plain(before["content"]) in _follow(kim, sid, fake)  # still part of the conversation


def test_losing_ai_context_keeps_answers_visible_but_out_of_the_prompt(client, w, fake, monkeypatch):
    kim = w["kim"]
    sid = _new(kim)
    first = _ask(kim, sid)["messages"][1]
    assert client.patch(f"/api/projects/{w['B']}/members/{w['members'][('kim', 'B')]}", json={"project_role": "MEMBER"}).status_code == 200
    monkeypatch.setitem(access.PERMISSIONS, "ai.context", frozenset(ALL - {"MEMBER"}))
    shown = kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert shown["withheld_reason"] is None and shown["content"] == first["content"]  # B is still visible to kim
    prompt = _follow(kim, sid, fake)
    assert _plain(first["content"]) not in prompt and "베타" not in prompt and "알파" in prompt


# ---- switching the conversation's project, moved records -------------------------------------------------------------------------


def test_switching_the_session_project_drops_turns_from_other_projects(client, w, fake):
    kim = w["kim"]
    sid = _new(kim)
    both = _ask(kim, sid)["messages"][1]  # A and B
    assert kim.patch(f"/api/chat/sessions/{sid}", json={"project_id": w["A"]}).status_code == 200
    a_turn = _ask(kim, sid, "알파 업무 알려줘")["messages"][3]
    prompt = _follow(kim, sid, fake)
    assert "<conversation>" in prompt and "알파 업무 알려줘" in prompt  # the A-only turn is kept
    assert "진행 중인 업무 알려줘" not in prompt and "베타" not in prompt  # the A+B turn is not
    assert a_turn["status"] == "DONE" and both["status"] == "DONE"


def test_a_task_moved_to_a_project_the_user_cannot_see(client, w, fake):
    kim = w["kim"]
    sid = _new(kim, w["A"])
    ans = _ask(kim, sid)["messages"][1]
    assert any(s["link"].get("task_id") == w["ta"] for s in ans["sources"])
    assert client.put(f"/api/meetings/{w['ma']}/project", json={"project_id": w["C"]}).status_code == 200  # the meeting and its task move to C
    moved = kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert moved["withheld_reason"] and "알파 결제 모듈" not in str(moved)
    assert w["lee"].get(f"/api/chat/sessions/{sid}").status_code == 404  # sessions stay private


def test_users_who_keep_their_permissions_see_everything(client, w, fake):
    lee = w["lee"]
    sid = _new(lee)
    ans = _ask(lee, sid)["messages"][1]
    _leave(client, w, "kim", "B")  # someone else's change
    again = lee.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert again == ans and again["withheld_reason"] is None
    assert any(s["link"] for s in again["sources"])
    assert _plain(ans["content"]) in _follow(lee, sid, fake)


# ---- answers without provenance ----------------------------------------------------------------------------------------------------


def test_answers_without_provenance_are_shown_but_never_reused(client, db, w, fake):
    kim = w["kim"]
    sid = _new(kim)
    s = db.get(ChatSession, sid)
    q = ChatMessage(session_id=sid, role="user", content="예전 질문", status="DONE")
    db.add(q)
    db.flush()
    db.add(ChatMessage(session_id=sid, role="assistant", content="예전 답변 내용", status="DONE", mode="AI", sources=None, scope=None))
    db.commit()
    m = kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert m["content"] == "예전 답변 내용" and m["provenance_unknown"] is True and m["withheld_reason"] is None
    assert "예전 답변 내용" not in _follow(kim, sid, fake)
    # in a conversation fixed to a project the user no longer sees, such an answer is withheld
    fixed = _new(kim, w["B"])
    db.add(ChatMessage(session_id=fixed, role="user", content="예전 질문", status="DONE"))
    db.flush()
    db.add(ChatMessage(session_id=fixed, role="assistant", content="예전 베타 답변", status="DONE", mode="AI", sources=None, scope=None))
    db.commit()
    _leave(client, w, "kim", "B")
    m = kim.get(f"/api/chat/sessions/{fixed}").json()["messages"][1]
    assert m["withheld_reason"] and m["content"] == ""
    assert s.user_id == uid(db, "kim")


def test_rule_replies_and_general_answers_need_no_project(client, db, w, fake):
    kim = w["kim"]
    sid = _new(kim)
    act = _ask(kim, sid, "메일 보내줘")["messages"][1]
    assert act["mode"] == "RULE" and act["provenance_unknown"] is False
    _leave(client, w, "kim", "B")
    assert kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]["withheld_reason"] is None
    assert db.scalar(select(ProjectMember.left_at).where(ProjectMember.id == w["members"][("kim", "B")])) is not None


# ---- deleted records, every role, AI panel and development support ------------------------------------------------------------


def test_a_deleted_record_keeps_its_text_but_loses_its_link(client, w, fake):
    kim = w["kim"]
    sid = _new(kim, w["A"])
    ans = _ask(kim, sid)["messages"][1]
    assert client.delete(f"/api/meetings/{w['ma']}").status_code in (200, 204)  # the meeting and its task are gone
    shown = kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert shown["withheld_reason"] is None and shown["content"] == ans["content"]  # it was A's, which kim still sees
    gone = [s for s in shown["sources"] if s.get("gone")]
    assert gone and all(s["link"] == {} for s in gone)


@pytest.mark.parametrize("role", sorted(ALL))
def test_every_role_loses_the_left_project_and_keeps_the_rest(client, db, w, fake, role):
    for k in "AB":
        assert client.patch(f"/api/projects/{w[k]}/members/{w['members'][('kim', k)]}", json={"project_role": role}).status_code == 200
    kim = w["kim"]
    sid, only_a = _new(kim), _new(kim, w["A"])
    _ask(kim, sid)
    a = _ask(kim, only_a)["messages"][1]
    _leave(client, w, "kim", "B")
    assert kim.get(f"/api/chat/sessions/{sid}").json()["messages"][1]["withheld_reason"]
    assert kim.get(f"/api/chat/sessions/{only_a}").json()["messages"][1]["content"] == a["content"]


def test_ai_panel_and_development_support_conversations_follow_the_same_rule(client, db, w, fake):
    from app.models import WbsItem

    kim = w["kim"]
    wb = WbsItem(project_id=w["B"], title="베타 비밀 설계", assignee_user_id=uid(db, "kim"), status="IN_PROGRESS")
    db.add(wb)
    db.commit()
    panel = kim.post(f"/api/work/WBS/{wb.id}/ai", json={"content": "요약해 줘"}).json()["session_id"]
    dev = kim.post("/api/dev/assist", json={"project_id": w["B"], "mode": "SIMILAR", "request": "베타 청약 비밀"}).json()["session_id"]
    assert "베타" in str(kim.get(f"/api/chat/sessions/{panel}").json()["messages"][1])
    _leave(client, w, "kim", "B")
    for sid in (panel, dev):
        d = kim.get(f"/api/chat/sessions/{sid}").json()
        assert d["project_hidden"] and d["project_name"] is None, sid
        assert all(m["withheld_reason"] for m in d["messages"] if m["role"] == "assistant" and m["status"] == "DONE"), sid
        assert "베타 비밀 설계" not in str(d["messages"][1]) and "베타 청약 비밀 기능" not in str(d["messages"][1])
    assert kim.get(f"/api/work/WBS/{wb.id}/ai").status_code == 404  # and the panel itself is gone


def test_me_access_lists_what_the_user_may_do_somewhere(client, db, w):
    a = w["kim"].get("/api/me/access").json()
    assert "ai.context" in a["permissions_any"] and "worklog.write" in a["permissions_any"]
    assert "report.create" not in a["permissions_any"] and "techenv.edit" not in a["permissions_any"]  # a developer leads nowhere
    assert client.patch(f"/api/projects/{w['B']}/members/{w['members'][('kim', 'B')]}", json={"project_role": "PL"}).status_code == 200
    assert "report.create" in w["kim"].get("/api/me/access").json()["permissions_any"]
    outsider = user_client(db, "nobody").get("/api/me/access").json()
    assert outsider["permissions_any"] == []
    assert set(client.get("/api/me/access").json()["permissions_any"]) == set(access.PERMISSIONS)  # ADMIN
