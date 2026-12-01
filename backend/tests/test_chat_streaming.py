"""Conversational assistant PHASE 3: live output and events.

* A general question streams the model's explanation as it is written (a draft, shown apart, not a record).
* A project answer streams only its stages; its text appears once it is verified.
* GET /api/chat/sessions/{id}/events (Server-Sent Events) sends hello → stage / partial → done (the final message, through
  the same permission filter as the session view). Polling stays the compatible path (`partial` on the PENDING answer).
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import select

from app.ai import registry
from app.db.session import SessionLocal
from app.models import ActionItem, ChatMessage, ChatSession, Meeting
from app.services import llm_service
from app.services.chat import events, store
from tests.test_chat import STATS, FakeChatLLM
from tests.test_si_access import user_client


# ---- reading a field of a JSON object while it is still being written ---------------------------------------------------------


@pytest.mark.parametrize("raw,want", [
    ('{"general_knowledge": "REST는 자', "REST는 자"),
    ('{"general_knowledge": "줄1\\n줄2 \\"따옴표\\" 끝', '줄1\n줄2 "따옴표" 끝'),
    ('{"general_knowledge": "유니코드 \\uac00', "유니코드 가"),
    ('{"general_knowledge": "잘린 이스케이프 \\u00', "잘린 이스케이프 "),
    ('{"general_knowledge": "끝난 값", "answer": "', "끝난 값"),
    ('{"answer": "기록', None),
    ('{"general_kno', None),
])
def test_partial_field(raw, want):
    assert events.partial_field(raw, "general_knowledge") == want


# ---- the Ollama call hands out the growing text -------------------------------------------------------------------------------------


class Out(BaseModel):
    general_knowledge: str


def test_ollama_call_reports_partial_text():
    chunks = ['{"general_knowledge": ', '"부분', ' 설명"}']

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        lines = [json.dumps({"message": {"content": c}, "done": False}) for c in chunks] + [json.dumps({"done": True, "eval_count": 3, "eval_duration": 1e9})]
        return httpx.Response(200, content="\n".join(lines).encode())

    seen = []
    token = llm_service.ON_PARTIAL.set(seen.append)
    try:
        out, _ = llm_service.chat_json(system="s", user="u", schema=Out, transport=httpx.MockTransport(handler))
    finally:
        llm_service.ON_PARTIAL.reset(token)
    assert out.general_knowledge == "부분 설명" and seen == ['{"general_knowledge": ', '{"general_knowledge": "부분', '{"general_knowledge": "부분 설명"}']


# ---- which answers stream ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def w(client, db):
    pid = client.post("/api/projects", json={"name": "스트림 시험", "project_code": "STR"}).json()["id"]
    m = Meeting(title="스트림 회의", meeting_date=date.today(), project_id=pid, created_by="tester")
    db.add(m)
    db.flush()
    db.add(ActionItem(meeting_id=m.id, project_id=pid, task="스트림 업무", assignee="김", deadline="", status="IN_PROGRESS", evidence="", timestamp=""))
    db.commit()
    return {"pid": pid, "sid": client.post("/api/chat/sessions", json={}).json()["id"]}


def _ask_pending(db, sid, q):
    s = db.get(ChatSession, sid)
    _, a = store.ask(db, s, q)
    return a.id


class Typing(FakeChatLLM):
    """Calls the live-output hook like the streaming Ollama call does, and records what the store had meanwhile."""

    def __init__(self, aid_box, **kw):
        super().__init__(**kw)
        self.aid_box, self.hook_set, self.partial_seen = aid_box, None, None

    def chat_json(self, **kw):
        hook = llm_service.ON_PARTIAL.get()
        self.hook_set = hook is not None
        if hook:
            hook('{"general_knowledge": "REST는 자원')
            self.partial_seen = store.partial(self.aid_box["aid"])
        return super().chat_json(**kw)


def test_a_general_question_streams_its_explanation(client, db, w):
    box = {}
    fake = Typing(box, answer="", general="REST는 자원을 URI로 표현하는 방식입니다.")
    registry.use_llm(fake)
    try:
        box["aid"] = _ask_pending(db, w["sid"], "REST란 무엇인가?")
        store.run(SessionLocal, box["aid"])
    finally:
        registry._llm = None  # noqa: SLF001
    assert fake.hook_set and fake.partial_seen == "REST는 자원"
    assert store.partial(box["aid"]) is None  # cleared once the answer is saved
    m = client.get(f"/api/chat/sessions/{w['sid']}").json()["messages"][-1]
    assert m["status"] == "DONE" and m["general_knowledge"].startswith("REST는") and m.get("partial") is None


def test_a_project_answer_streams_no_text_before_it_is_verified(client, db, w):
    box = {}
    fake = Typing(box)
    registry.use_llm(fake)
    try:
        box["aid"] = _ask_pending(db, w["sid"], "진행 중인 업무 알려줘")
        store.run(SessionLocal, box["aid"])
    finally:
        registry._llm = None  # noqa: SLF001
    assert fake.hook_set is False  # no draft text of a records answer is ever shown
    assert client.get(f"/api/chat/sessions/{w['sid']}").json()["messages"][-1]["status"] == "DONE"


def test_polling_sees_the_draft_too(client, db, w):
    aid = _ask_pending(db, w["sid"], "REST란 무엇인가?")
    store.set_partial(aid, "작성 중인 설명")
    m = client.get(f"/api/chat/sessions/{w['sid']}").json()["messages"][-1]
    assert (m["status"], m["partial"]) == ("PENDING", "작성 중인 설명")
    store.clear_partial(aid)


# ---- the event stream ------------------------------------------------------------------------------------------------------------------


def _parse(chunks):
    out = []
    for c in chunks:
        if c.startswith(":"):
            continue
        ev = dict(line.split(": ", 1) for line in c.strip().split("\n") if ": " in line)
        out.append((ev.get("event"), json.loads(ev["data"]) if "data" in ev else None))
    return out


def test_event_stream_sends_stage_partial_and_the_final_answer(client, db, w):
    aid = _ask_pending(db, w["sid"], "REST란 무엇인가?")
    uid = db.get(ChatSession, w["sid"]).user_id
    steps = iter([
        lambda: (store.set_partial(aid, "REST는"), None),
        lambda: _finish(aid),
    ])

    def tick(_s):
        next(steps, lambda: None)()

    def present(dbs, s):
        return [{"id": m.id, "status": m.status, "content": m.content} for m in store.messages(dbs, s.id)]

    got = _parse(list(events.stream(SessionLocal, w["sid"], uid, present=present, sleep=tick, poll=0, max_seconds=5)))
    kinds = [k for k, _ in got]
    assert kinds[0] == "hello" and "stage" in kinds and "partial" in kinds and kinds[-1] == "done"
    assert next(d for k, d in got if k == "partial")["text"] == "REST는"
    assert got[-1][1]["message"]["status"] == "DONE" and got[-1][1]["message"]["content"] == "끝난 답변"


def _finish(aid):
    with SessionLocal() as s2:
        m = s2.get(ChatMessage, aid)
        m.status, m.stage, m.content = "DONE", None, "끝난 답변"
        s2.commit()
    store.clear_partial(aid)
    store._ACTIVE.discard(aid)  # noqa: SLF001


def test_event_stream_ends_at_once_when_nothing_is_pending(client, db, w):
    uid = db.get(ChatSession, w["sid"]).user_id
    got = _parse(list(events.stream(SessionLocal, w["sid"], uid, present=lambda d, s: [], sleep=lambda _s: None, poll=0, max_seconds=5)))
    assert [k for k, _ in got] == ["hello", "idle"]


def test_event_stream_ends_an_orphan(client, db, w):
    db.add(ChatMessage(session_id=w["sid"], role="user", content="q", status="DONE"))
    db.flush()
    orphan = ChatMessage(session_id=w["sid"], role="assistant", content="", status="PENDING", stage="GENERATE")
    db.add(orphan)
    db.commit()
    uid = db.get(ChatSession, w["sid"]).user_id
    got = _parse(list(events.stream(SessionLocal, w["sid"], uid, present=lambda d, s: [{"id": m.id, "status": m.status} for m in store.messages(d, s.id)],
                                    sleep=lambda _s: None, poll=0, max_seconds=5)))
    assert got[-1][0] == "done" and got[-1][1]["message"]["status"] == "FAILED"


def test_events_api_is_the_owners_only(client, db, w):
    r = client.get(f"/api/chat/sessions/{w['sid']}/events")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in r.headers["cache-control"] and r.headers["x-accel-buffering"] == "no"
    assert [k for k, _ in _parse(r.text.split("\n\n")[:-1] if r.text.endswith("\n\n") else r.text.split("\n\n"))] == ["hello", "idle"]
    assert user_client(db, "someone").get(f"/api/chat/sessions/{w['sid']}/events").status_code == 404
    assert db.scalar(select(ChatSession.id).where(ChatSession.id == w["sid"])) is not None
    assert STATS


def test_a_new_draft_wakes_the_stream_at_once():
    import threading
    import time as _t

    t = threading.Timer(0.05, lambda: store.set_partial("x" * 32, "초안"))
    t0 = _t.monotonic()
    t.start()
    store.wait_change(5)
    waited = _t.monotonic() - t0
    store.clear_partial("x" * 32)
    assert waited < 1  # woken by the draft, not by the 5-second timeout
