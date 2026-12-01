"""Conversational assistant PHASE 4: long conversations and project evidence.

* The model sees the recent turns in full and the earlier ones as a short digest, inside a fixed character budget.
* Citation numbers of earlier answers ([S3]) never reach the prompt: they named other records than this turn's [S3].
* A follow-up keeps its project over several turns and finds its records with the topic of the turn before
  ("그건 누가 맡았어?" after a question about CheckMATE errors) — never the same words in another project.
* A follow-up that looks like a general question ("그 오류 원인은 뭐였지?") stays a question about the records.
* What the answer used from the conversation is recorded (scope.context) — turns left out for permissions are counted.
Nothing is stored: the context is rebuilt from the conversation, with the current permissions, for every answer.
"""

from __future__ import annotations

import re

import pytest

from app.agents import chat_orchestrator as orch
from app.ai import registry
from app.db.session import SessionLocal
from app.models import ChatMessage, ChatSession
from app.services.chat import store
from tests.test_chat import TODAY, FakeChatLLM
from tests.history_eval import seed


@pytest.fixture
def data(db):
    return seed(db)


@pytest.fixture
def fake():
    f = FakeChatLLM()
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


def _named(a, how="MENTIONED", topic=None):
    d = {"how": how, "projects": [{"id": a.id, "name": a.name}], "kinds": ["SEARCH"]}
    if topic:
        d["topic"] = topic
    return d


def _conversation(prompt: str) -> str:
    m = re.search(r"<conversation>\n(.*?)\n</conversation>", prompt, re.S)
    return m.group(1) if m else ""


def _records(prompt: str) -> str:
    m = re.search(r"<work_records>\n(.*?)\n</work_records>", prompt, re.S)
    return m.group(1) if m else ""


# ---- the conversation block -----------------------------------------------------------------------------------------------------


def test_a_long_conversation_fits_the_budget_recent_turns_in_full_earlier_ones_as_a_digest(db, data, fake):
    a = data["A"]
    history = [orch.Turn(f"{i}번째 질문: 테스트 서버 증설 예산 확인 " + "가" * 250, f"{i}번째 답변 [S{i}] " + "나" * 900, _named(a)) for i in range(1, 13)]
    r = orch.answer(db, "그중 지연된 건?", history=history, today=TODAY)
    conv = _conversation(fake.calls[-1]["user"])
    assert len(conv) <= orch.HISTORY_CHARS + 200  # the fixed budget (+ the two header lines)
    assert "비서: 12번째 답변" in conv and "비서: 11번째 답변" in conv  # the last turns in full
    assert "앞선 대화" in conv and "- 10번째 질문" in conv and "- 5번째 질문" in conv  # turns before as a digest
    assert not re.search(r"(?<!\d)[1-4]번째 질문", conv)  # the oldest ones beyond the budget are dropped
    assert not re.search(r"\[S\d+\]", conv)  # earlier citation numbers named other records
    ctx = r.scope["context"]
    assert ctx["recent"] + ctx["earlier"] <= 12 and ctx["recent"] >= 1 and ctx["earlier"] >= 1


def test_short_turns_keep_four_recent_turns_and_a_digest(db, data, fake):
    a = data["A"]
    history = [orch.Turn(f"질문{i}", f"답변{i} [S1]", _named(a)) for i in range(1, 13)]
    r = orch.answer(db, "그중 지연된 건?", history=history, today=TODAY)
    assert {k: r.scope["context"][k] for k in ("recent", "earlier")} == {"recent": orch.RECENT_TURNS, "earlier": 12 - orch.RECENT_TURNS}


def test_a_short_conversation_is_passed_in_full(db, data, fake):
    a = data["A"]
    r = orch.answer(db, "그중 지연된 건?", history=[orch.Turn("방카슈랑스 미완료 업무", "약관 원본 텍스트 수급이 남았습니다 [S2].", _named(a))], today=TODAY)
    conv = _conversation(fake.calls[-1]["user"])
    assert "방카슈랑스 미완료 업무" in conv and "약관 원본 텍스트 수급이 남았습니다." in conv and "앞선 대화" not in conv
    assert {k: r.scope["context"][k] for k in ("recent", "earlier", "excluded", "follow_up")} == {"recent": 1, "earlier": 0, "excluded": 0, "follow_up": True}


def test_no_conversation_no_block(db, data, fake):
    r = orch.answer(db, "방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", today=TODAY)
    assert "<conversation>" not in fake.calls[-1]["user"] and "context" not in r.scope


# ---- follow-ups and project evidence -----------------------------------------------------------------------------------------------


def test_a_follow_up_finds_its_records_with_the_topic_before_and_never_the_other_project(db, data, fake):
    a, b = data["A"], data["B"]
    first = orch.answer(db, "방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", today=TODAY)
    assert first.scope["how"] == "MENTIONED"
    t1 = orch.Turn("방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", first.content, first.scope)
    r = orch.answer(db, "그건 누가 맡았어?", history=[t1], today=TODAY)
    recs = _records(fake.calls[-1]["user"])
    assert r.scope["how"] == "FOLLOW_UP" and {s["project_id"] for s in r.sources} == {a.id}
    assert "CheckMATE 오류 분석 회의" in recs  # M4, where the re-check was assigned
    assert b.name not in recs  # the decoy project has the same words
    assert r.scope["context"]["follow_up"] is True and "checkmate" in r.scope["context"]["topic_from_before"].lower()
    # the same question on its own finds nothing to answer from
    alone = orch.answer(db, "그건 누가 맡았어?", session_project_id=a.id, today=TODAY)
    assert alone.mode == "RULE" and alone.content.startswith("확인 불가")


def test_the_project_is_kept_over_several_follow_ups(db, data, fake):
    a = data["A"]
    t1 = orch.Turn("방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", "…", _named(a, topic="CheckMATE 오류"))
    r2 = orch.answer(db, "그건 누가 맡았어?", history=[t1], today=TODAY)
    t2 = orch.Turn("그건 누가 맡았어?", r2.content, r2.scope)
    r3 = orch.answer(db, "마감은 언제야?", history=[t1, t2], today=TODAY)
    assert r3.scope["how"] == "FOLLOW_UP" and {s["project_id"] for s in r3.sources} == {a.id}
    assert "checkmate" in r3.scope["context"]["topic_from_before"].lower()  # carried over two turns
    assert data["B"].name not in _records(fake.calls[-1]["user"])


def test_a_referring_question_that_looks_general_stays_about_the_records(db, data, fake):
    a = data["A"]
    t1 = orch.Turn("방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", "…", _named(a, topic="CheckMATE 오류"))
    r = orch.answer(db, "그 오류 원인은 뭐였지?", history=[t1], today=TODAY)
    assert r.intent != "GENERAL" and r.sources and "반올림" in _records(fake.calls[-1]["user"])
    # without a conversation the same words are still a general question
    fake.general = "일반적인 설명"
    assert orch.answer(db, "그 오류 원인은 뭐였지?", today=TODAY).intent == "GENERAL"


def test_a_new_question_naming_its_project_does_not_borrow_the_subject_before(db, data, fake):
    a = data["A"]
    t1 = orch.Turn("방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", "…", _named(a, topic="CheckMATE 오류"))
    r = orch.answer(db, "방카슈랑스 미결 이슈 알려줘", history=[t1], today=TODAY)
    assert r.scope["how"] == "MENTIONED" and r.scope["context"]["follow_up"] is False and not r.scope["context"]["topic_from_before"]
    # one with a subject of its own is searched with its own words
    r2 = orch.answer(db, "아까 말한 서버 증설은 어떻게 됐어?", history=[t1], today=TODAY)
    assert r2.scope["context"]["follow_up"] is False and "증설" in _records(fake.calls[-1]["user"])


def test_a_general_knowledge_turn_lends_no_subject(db, data, fake):
    """Found in PHASE 5 screen checks: after "REST API란?" (and a stopped question), "그건 누가 맡았어?" searched "rest api"."""
    t1 = orch.Turn("REST API란 무엇인가?", "업무 기록에서는 관련 내용을 찾지 못했습니다.", {"how": "ALL", "projects": [], "kinds": ["GENERAL"], "topic": "rest api"})
    r = orch.answer(db, "그건 누가 맡았어?", history=[t1], session_project_id=data["A"].id, today=TODAY)
    assert r.scope["context"]["follow_up"] is False and not r.scope["context"]["topic_from_before"]


def test_a_follow_up_without_records_says_so(db, data, fake):
    a = data["A"]
    t1 = orch.Turn("방카슈랑스 연말 회식 장소 알려줘", "확인 불가", _named(a, topic="연말 회식 장소"))
    r = orch.answer(db, "그건 언제야?", history=[t1], today=TODAY)
    assert r.mode == "RULE" and r.content.startswith("확인 불가") and fake.calls == []  # nothing found → no model call


def test_a_meeting_analysis_in_progress_still_records_the_context(db, data, fake):
    from app.models import Job

    a = data["A"]
    db.add(Job(meeting_id=data["M"]["M1"].id, status="ANALYZING"))
    db.commit()
    t1 = orch.Turn("방카슈랑스 CheckMATE 오류 관련 자료 찾아줘", "…", _named(a, topic="CheckMATE 오류"))
    r = orch.answer(db, "그건 누가 맡았어?", history=[t1], today=TODAY)
    assert r.mode == "RECORDS" and fake.calls == [] and r.scope["context"]["follow_up"] is True
    assert {s["project_id"] for s in r.sources} == {a.id}


# ---- through the store: permissions decide which turns count ------------------------------------------------------------------------


def _say(db, sid, q, answer_scope, content="답변입니다."):
    """A finished turn as the store keeps it."""
    db.add(ChatMessage(session_id=sid, role="user", content=q, status="DONE"))
    db.flush()
    db.add(ChatMessage(session_id=sid, role="assistant", content=content, status="DONE", mode="AI", scope=answer_scope, sources=[]))
    db.commit()


def test_member_long_conversation_after_losing_a_project(client, db, data, fake):
    from tests.test_si_access import uid, user_client

    a, b = data["A"], data["B"]
    c = user_client(db, "longtalk")
    member = {}
    for p in (a, b):
        r = client.post(f"/api/projects/{p.id}/members", json={"user_id": uid(db, "longtalk"), "project_role": "DEVELOPER"})
        assert r.status_code == 201
        member[p.id] = r.json()["id"]
    sid = c.post("/api/chat/sessions", json={}).json()["id"]
    _say(db, sid, "변액보험 서버 증설 예산은?", _named(b), "변액 예산 비밀 내용")
    for i in range(6):
        _say(db, sid, f"방카슈랑스 CheckMATE 오류 {i}차 확인", _named(a, topic="CheckMATE 오류"), f"방카 답변 {i}")
    assert client.delete(f"/api/projects/{b.id}/members/{member[b.id]}").status_code in (200, 204)
    r = c.post(f"/api/chat/sessions/{sid}/messages", json={"content": "그건 누가 맡았어?"})
    assert r.status_code == 202
    prompt = fake.calls[-1]["user"]
    assert "변액 예산 비밀 내용" not in prompt and "변액보험 서버 증설" not in prompt
    assert "방카 답변 5" in prompt and "오류 0차 확인" in prompt  # the rest of the long conversation is there
    last = c.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert last["status"] == "DONE" and last["scope"]["context"]["excluded"] == 1
    assert {s["project_id"] for s in last["sources"]} == {a.id}


def test_history_reads_only_the_turns_it_needs(client, db, data):
    """A very long conversation: only the newest turns are looked at (each permission check may read records)."""
    s = db.get(ChatSession, client.post("/api/chat/sessions", json={}).json()["id"])
    for i in range(60):
        _say(db, s.id, f"질문 {i}", None, f"답 {i}")
    q = ChatMessage(session_id=s.id, role="user", content="마지막", status="DONE")
    db.add(q)
    db.commit()
    seen = []
    from app.services.chat import visibility

    real = visibility.usable

    def counting(*a, **k):
        seen.append(1)
        return real(*a, **k)

    visibility.usable = counting
    try:
        turns, excluded = store._history(db, s, q, None, None)  # noqa: SLF001
    finally:
        visibility.usable = real
    assert len(turns) == orch.RECENT_TURNS + orch.EARLIER_TURNS and excluded == 0
    assert len(seen) == len(turns) <= store.HISTORY_LOOK_BACK  # not all 60
    assert turns[-1].question == "질문 59"
    with SessionLocal() as s2:
        assert s2.get(ChatSession, s.id) is not None
