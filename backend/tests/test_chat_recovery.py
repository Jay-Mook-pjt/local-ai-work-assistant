"""Conversational assistant PHASE 2: an answer never stays PENDING — restart, orphaned answers, duplicate submits, stop,
retry, progress stages, queue position, a meeting analysis running at the same time, Ollama delays and errors."""

from __future__ import annotations

import json
import threading
from datetime import date
import time

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import func, select

from app.ai import registry
from app.db.session import SessionLocal
from app.models import ActionItem, ChatMessage, ChatSession, Job, Meeting
from app.services import llm_service
from app.services.chat import store
from tests.test_chat import FakeChatLLM
from tests.test_si_access import user_client


@pytest.fixture
def fake():
    f = FakeChatLLM()
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


@pytest.fixture
def w(client, db):
    pid = client.post("/api/projects", json={"name": "복구 시험", "project_code": "RCV"}).json()["id"]
    m = Meeting(title="복구 회의", meeting_date=date.today(), project_id=pid, created_by="tester")
    db.add(m)
    db.flush()
    db.add(ActionItem(meeting_id=m.id, project_id=pid, task="복구 업무 정리", assignee="김", deadline="", status="IN_PROGRESS", evidence="", timestamp=""))
    db.commit()
    sid = client.post("/api/chat/sessions", json={"project_id": pid}).json()["id"]
    return {"pid": pid, "sid": sid}


def _pending(db, sid, q="진행 중인 업무 알려줘"):
    """A question with its PENDING answer, as the API creates it, but not run."""
    s = store.get_session(db, sid, db.scalar(select(ChatSession.user_id).where(ChatSession.id == sid)))
    _, a = store.ask(db, s, q)
    return a.id


def _answer(client, sid):
    return client.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]


# ---- restart and orphans ----------------------------------------------------------------------------------------------------------


def test_restart_marks_unfinished_answers_failed_and_they_can_be_retried(client, db, w, fake):
    aid = _pending(db, w["sid"])
    assert store.fail_interrupted(db) == 1  # what the backend does when it starts
    a = _answer(client, w["sid"])
    assert (a["status"], a["stage"]) == ("FAILED", None) and "다시 시작" in a["content"]
    r = client.post(f"/api/chat/messages/{aid}/retry")
    assert r.status_code == 202 and r.json()["status"] == "PENDING" and r.json()["attempt"] == 2
    a = _answer(client, w["sid"])
    assert a["id"] == aid and a["status"] == "DONE" and a["mode"] == "AI" and a["attempt"] == 2  # the same place in the conversation


def test_an_answer_nobody_is_working_on_does_not_stay_pending(client, db, w, fake):
    db.add(ChatMessage(session_id=w["sid"], role="user", content="질문", status="DONE"))
    db.flush()
    orphan = ChatMessage(session_id=w["sid"], role="assistant", content="", status="PENDING", stage="GENERATE")
    db.add(orphan)
    db.commit()
    a = _answer(client, w["sid"])
    assert a["id"] == orphan.id and a["status"] == "FAILED" and "중단" in a["content"]
    assert client.post(f"/api/chat/messages/{orphan.id}/retry").status_code == 202
    assert _answer(client, w["sid"])["status"] == "DONE"


# ---- duplicate submits ------------------------------------------------------------------------------------------------------------


def test_two_submits_at_the_same_moment_make_one_answer(client, db, w, monkeypatch):
    real = store._has_pending  # noqa: SLF001

    def slow(db_, s):
        found = real(db_, s)
        time.sleep(0.2)  # widen the gap between "is something pending?" and creating the answer
        return found

    monkeypatch.setattr(store, "_has_pending", slow)
    results = []

    def submit():
        with SessionLocal() as s2:
            sess = s2.get(ChatSession, w["sid"])
            try:
                store.ask(s2, sess, "진행 중인 업무 알려줘")
                results.append("ok")
            except store.ChatError as exc:
                results.append(exc.status_code)

    ts = [threading.Thread(target=submit) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(results, key=str) == [409, "ok"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.session_id == w["sid"],
                                                                                                  ChatMessage.role == "assistant")) == 1


def test_a_second_question_while_one_is_pending_is_refused(client, db, w):
    _pending(db, w["sid"])
    assert client.post(f"/api/chat/sessions/{w['sid']}/messages", json={"content": "또 질문"}).status_code == 409


# ---- stop ---------------------------------------------------------------------------------------------------------------------------


def test_stop_before_the_answer_starts(client, db, w, fake):
    aid = _pending(db, w["sid"])
    r = client.post(f"/api/chat/messages/{aid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    store.run(SessionLocal, aid)
    assert _answer(client, w["sid"])["status"] == "CANCELLED" and fake.calls == []  # the queued run does nothing
    assert client.post(f"/api/chat/messages/{aid}/cancel").status_code == 409  # nothing left to stop


def test_stop_while_the_model_is_writing(client, db, w):
    holder = {}

    class Slow(FakeChatLLM):
        def chat_json(self, **kw):
            assert store.stop_requested(holder["aid"]) is False
            r = client.post(f"/api/chat/messages/{holder['aid']}/cancel")  # the user presses 중지 meanwhile
            assert r.status_code == 200
            assert store.stop_requested(holder["aid"]) is True  # what the Ollama call checks between chunks
            return super().chat_json(**kw)

    registry.use_llm(Slow())
    try:
        holder["aid"] = _pending(db, w["sid"])
        store.run(SessionLocal, holder["aid"])
    finally:
        registry._llm = None  # noqa: SLF001
    a = _answer(client, w["sid"])
    assert a["status"] == "CANCELLED" and a["content"] == "중지했습니다." and a["sources"] in (None, [])  # the late result is dropped


def test_only_the_owner_stops_or_retries(client, db, w):
    aid = _pending(db, w["sid"])
    other = user_client(db, "other")
    assert other.post(f"/api/chat/messages/{aid}/cancel").status_code == 404
    assert other.post(f"/api/chat/messages/{aid}/retry").status_code == 404
    assert client.post(f"/api/chat/messages/{aid}/retry").status_code == 409  # still pending: nothing to retry
    assert client.post(f"/api/chat/messages/{'0' * 32}/cancel").status_code == 404


def test_retry_waits_for_the_conversation(client, db, w, fake):
    first = _pending(db, w["sid"])
    client.post(f"/api/chat/messages/{first}/cancel")
    _pending(db, w["sid"], "다른 질문")  # a newer question is pending
    assert client.post(f"/api/chat/messages/{first}/retry").status_code == 409


# ---- progress and queue -------------------------------------------------------------------------------------------------------------


def test_progress_stages_and_queue_position(client, db, w):
    other = client.post("/api/chat/sessions", json={"project_id": w["pid"]}).json()["id"]
    a1 = _pending(db, w["sid"])
    a2 = _pending(db, other)
    q = client.get(f"/api/chat/sessions/{other}").json()["messages"][-1]
    assert (q["stage"], q["queue_ahead"]) == ("QUEUED", 1)
    seen = []

    class Watch(FakeChatLLM):
        def chat_json(self, **kw):
            with SessionLocal() as s2:
                seen.append(s2.get(ChatMessage, a1).stage)
            return super().chat_json(**kw)

    registry.use_llm(Watch())
    try:
        store.run(SessionLocal, a1)
    finally:
        registry._llm = None  # noqa: SLF001
    done = client.get(f"/api/chat/sessions/{w['sid']}").json()["messages"][-1]
    assert seen == ["GENERATE"] and done["stage"] is None and done["started_at"] and done["status"] == "DONE"
    assert client.get(f"/api/chat/sessions/{other}").json()["messages"][-1]["queue_ahead"] == 0
    assert a2


# ---- meeting analysis, Ollama delay / error -------------------------------------------------------------------------------------------


def test_a_running_meeting_analysis_keeps_the_model_for_itself(client, db, w, fake):
    m = db.scalar(select(Meeting))
    db.add(Job(meeting_id=m.id, status="ANALYZING"))
    db.commit()
    assert client.post(f"/api/chat/sessions/{w['sid']}/messages", json={"content": "진행 중인 업무 알려줘"}).status_code == 202
    a = _answer(client, w["sid"])
    assert a["status"] == "DONE" and a["mode"] == "RECORDS" and fake.calls == [] and any("회의 분석" in n for n in a["notes"])


@pytest.mark.parametrize("err", ["LLM 응답 시간이 900초를 초과했습니다.", "Ollama에 연결할 수 없습니다 (http://127.0.0.1:11434)."])
def test_ollama_delay_or_error_ends_in_a_visible_state(client, db, w, err):
    registry.use_llm(FakeChatLLM(error=llm_service.LLMError(err)))
    try:
        assert client.post(f"/api/chat/sessions/{w['sid']}/messages", json={"content": "진행 중인 업무 알려줘"}).status_code == 202
    finally:
        registry._llm = None  # noqa: SLF001
    a = _answer(client, w["sid"])
    assert a["status"] == "DONE" and a["mode"] == "RECORDS" and any(err in n for n in a["notes"])


# ---- the Ollama call itself can stop mid-way ---------------------------------------------------------------------------------------------


class Out(BaseModel):
    answer: str


def _streaming_transport(chunks, seen):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["stream"])
        if not body["stream"]:
            return httpx.Response(200, json={"message": {"content": "".join(chunks)}, "done": True, "eval_count": 3, "eval_duration": 1e9})
        lines = [json.dumps({"message": {"content": c}, "done": False}) for c in chunks]
        lines.append(json.dumps({"message": {"content": ""}, "done": True, "eval_count": 3, "eval_duration": 1e9, "prompt_eval_count": 5}))
        return httpx.Response(200, content="\n".join(lines).encode())

    return httpx.MockTransport(handler)


def test_the_ollama_call_streams_only_when_it_may_be_stopped():
    chunks, seen = ['{"answer": ', '"부분', '답변"}'], []
    plain, _ = llm_service.chat_json(system="s", user="u", schema=Out, transport=_streaming_transport(chunks, seen))
    token = llm_service.STOP_CHECK.set(lambda: False)
    try:
        streamed, stats = llm_service.chat_json(system="s", user="u", schema=Out, transport=_streaming_transport(chunks, seen))
    finally:
        llm_service.STOP_CHECK.reset(token)
    assert seen == [False, True] and plain == streamed and streamed.answer == "부분답변" and stats.output_tokens == 3


def test_a_stop_request_ends_the_ollama_call():
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 1  # stop after the first chunk

    token = llm_service.STOP_CHECK.set(stop)
    try:
        with pytest.raises(llm_service.LLMCancelled):
            llm_service.chat_json(system="s", user="u", schema=Out, transport=_streaming_transport(['{"answer": ', '"x"}'], []))
    finally:
        llm_service.STOP_CHECK.reset(token)
