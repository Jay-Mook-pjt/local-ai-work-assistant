"""Conversational assistant PHASE 5: the routes added by PHASES 2–4 (stop, retry, event stream) for every role, for another
user, for the administrator, without login and without the CSRF header — and what the event stream hands out after a
permission change. Expected codes: a number, or a set ({403, 404} = a refusal that shows nothing)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.ai import registry
from app.db.session import SessionLocal
from app.main import app
from app.models import ChatSession
from app.services.chat import events, store
from tests.test_chat import FakeChatLLM
from tests.test_chat_permission_history import _meeting
from tests.test_si_access import uid, user_client

ROLES = ("PM", "PL", "DEVELOPER", "TESTER", "MEMBER")


@pytest.fixture
def fake():
    f = FakeChatLLM(answer="기록에 따르면 진행 중인 업무가 있습니다 [S1].")
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


@pytest.fixture
def w(client, db):
    A = client.post("/api/projects", json={"name": "매트릭스 알파", "project_code": "MXA"}).json()["id"]
    B = client.post("/api/projects", json={"name": "매트릭스 베타", "project_code": "MXB"}).json()["id"]
    _meeting(db, A, "알파 회의", "알파 정산 모듈 개발", "알파 정산 모듈 일정")
    _meeting(db, B, "베타 회의", "베타 비밀 연동 개발", "베타 비밀 연동 일정")
    db.commit()
    users, members = {}, {}
    for r in ROLES:
        name = f"mx{r.lower()}"
        users[r] = user_client(db, name)
        for p in (A, B):
            res = client.post(f"/api/projects/{p}/members", json={"user_id": uid(db, name), "project_role": r})
            assert res.status_code == 201
            members[(r, p)] = res.json()["id"]
    return {"A": A, "B": B, "users": users, "members": members}


def _pending(db, sid):
    """A question with its answer still PENDING (as the API leaves it before the background run)."""
    s = db.get(ChatSession, sid)
    _, a = store.ask(db, s, "진행 중인 업무 알려줘")
    return a.id


def _events(c, sid):
    r = c.get(f"/api/chat/sessions/{sid}/events")
    out = []
    for chunk in r.text.split("\n\n"):
        if not chunk.strip() or chunk.startswith(":"):
            continue
        ev = dict(line.split(": ", 1) for line in chunk.split("\n") if ": " in line)
        out.append((ev.get("event"), json.loads(ev["data"])))
    return r.status_code, out


# ---- every role: its own conversation works, nobody else's ------------------------------------------------------------------------


@pytest.mark.parametrize("role", ROLES)
def test_every_role_stops_retries_and_follows_its_own_answers(client, db, w, fake, role):
    me = w["users"][role]
    sid = me.post("/api/chat/sessions", json={"project_id": w["A"]}).json()["id"]
    aid = _pending(db, sid)
    uid_ = db.get(ChatSession, sid).user_id
    got = list(events.stream(SessionLocal, sid, uid_, present=lambda d, x: [], sleep=lambda _s: None, poll=0, max_seconds=0))
    assert [c.split("\n")[0] for c in got if c.startswith("event:")] == ["event: hello", "event: stage", "event: timeout"]  # still waiting
    assert me.post(f"/api/chat/messages/{aid}/cancel").json()["status"] == "CANCELLED"
    code, evs = _events(me, sid)
    assert [k for k, _ in evs] == ["hello", "idle"]  # nothing left to follow
    r = me.post(f"/api/chat/messages/{aid}/retry")
    assert r.status_code == 202
    done = me.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert done["status"] == "DONE" and done["attempt"] == 2 and {s["project_id"] for s in done["sources"]} == {w["A"]}

    other = w["users"][next(x for x in ROLES if x != role)]
    assert other.get(f"/api/chat/sessions/{sid}/events").status_code == 404
    assert other.post(f"/api/chat/messages/{aid}/cancel").status_code == 404
    assert other.post(f"/api/chat/messages/{aid}/retry").status_code == 404


def test_the_administrator_does_not_read_other_peoples_conversations(client, db, w, fake):
    me = w["users"]["MEMBER"]
    sid = me.post("/api/chat/sessions", json={}).json()["id"]
    aid = _pending(db, sid)
    assert client.get(f"/api/chat/sessions/{sid}").status_code == 404  # client = ADMIN
    assert client.get(f"/api/chat/sessions/{sid}/events").status_code == 404
    assert client.post(f"/api/chat/messages/{aid}/cancel").status_code == 404
    assert client.post(f"/api/chat/messages/{aid}/retry").status_code == 404
    assert sid not in {s["id"] for s in client.get("/api/chat/sessions").json()}


def test_without_login_or_csrf_header(client, db, w):
    me = w["users"]["PM"]
    sid = me.post("/api/chat/sessions", json={}).json()["id"]
    aid = _pending(db, sid)
    anon = TestClient(app, headers={"X-Requested-With": "lawa"})
    assert anon.get(f"/api/chat/sessions/{sid}/events").status_code == 401
    assert anon.post(f"/api/chat/messages/{aid}/cancel").status_code == 401
    assert anon.post(f"/api/chat/messages/{aid}/retry").status_code == 401
    no_csrf = TestClient(app)
    no_csrf.cookies = me.cookies
    assert no_csrf.post(f"/api/chat/messages/{aid}/cancel").status_code == 403  # a changing request needs the header
    assert no_csrf.post(f"/api/chat/messages/{aid}/retry").status_code == 403
    assert me.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]["status"] == "PENDING"  # the refused stop changed nothing
    me.post(f"/api/chat/messages/{aid}/cancel")
    assert no_csrf.get(f"/api/chat/sessions/{sid}/events").status_code == 200  # reading does not (EventSource cannot send it)


@pytest.mark.parametrize("bad", ["0" * 31, "../" + "0" * 29, "Z" * 32])
def test_malformed_ids_are_refused(w, bad):
    me = w["users"]["PM"]
    assert me.get(f"/api/chat/sessions/{bad}/events").status_code in (404, 422)
    assert me.post(f"/api/chat/messages/{bad}/cancel").status_code in (404, 422)


# ---- permission changes reach the new paths ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ROLES)
def test_the_event_streams_final_answer_passes_the_same_permission_filter(client, db, w, fake, role):
    me = w["users"][role]
    sid = me.post("/api/chat/sessions", json={}).json()["id"]  # both projects
    aid = _pending(db, sid)
    store.run(SessionLocal, aid)  # the answer is made while the user is in both projects …
    assert client.delete(f"/api/projects/{w['B']}/members/{w['members'][(role, w['B'])]}").status_code in (200, 204)
    # … and the screen hears about it after leaving B: the stream's final message is withheld like the session view
    s = db.get(ChatSession, sid)
    with SessionLocal() as d2:
        from app.api.chat import _messages_for
        from app.models import User

        user = d2.get(User, s.user_id)
        shown = [m.model_dump(mode="json") for m in _messages_for(d2, user, d2.get(ChatSession, sid))]
    got = list(events.stream(SessionLocal, sid, s.user_id, present=lambda dbs, sess: shown, sleep=lambda _s: None, poll=0, max_seconds=5))
    assert any(c.startswith("event: idle") for c in got)  # already finished: nothing to follow
    m = me.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert m["withheld_reason"] and m["content"] == "" and m["sources"] == [] and m["partial"] is None
    assert "베타" not in json.dumps(m, ensure_ascii=False)


def test_a_finished_stream_answer_is_withheld_when_the_project_was_left_meanwhile(client, db, w, fake):
    me, role = w["users"]["DEVELOPER"], "DEVELOPER"
    sid = me.post("/api/chat/sessions", json={}).json()["id"]
    aid = _pending(db, sid)

    def tick(_s):  # while the screen listens: the answer is made, then the user leaves B
        if store.partial(aid) is None and not getattr(tick, "done", False):
            tick.done = True
            store.run(SessionLocal, aid)
            client.delete(f"/api/projects/{w['B']}/members/{w['members'][(role, w['B'])]}")

    from app.api.chat import _messages_for
    from app.models import User

    def present(dbs, sess):
        return [m.model_dump(mode="json") for m in _messages_for(dbs, dbs.get(User, sess.user_id), sess)]

    uid_ = db.get(ChatSession, sid).user_id
    got = list(events.stream(SessionLocal, sid, uid_, present=present, sleep=tick, poll=0, max_seconds=5))
    done = json.loads([c for c in got if c.startswith("event: done")][0].split("data: ", 1)[1])
    assert done["message"]["withheld_reason"] and done["message"]["content"] == "" and done["message"]["sources"] == []
    assert "베타" not in json.dumps(done, ensure_ascii=False)


def test_a_retry_after_leaving_a_project_answers_from_what_is_left(client, db, w, fake):
    me, role = w["users"]["PL"], "PL"
    sid = me.post("/api/chat/sessions", json={}).json()["id"]
    aid = _pending(db, sid)
    me.post(f"/api/chat/messages/{aid}/cancel")
    client.delete(f"/api/projects/{w['B']}/members/{w['members'][(role, w['B'])]}")
    assert me.post(f"/api/chat/messages/{aid}/retry").status_code == 202
    m = me.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert m["status"] == "DONE" and not m["withheld_reason"] and {s["project_id"] for s in m["sources"]} == {w["A"]}
    assert "베타" not in fake.calls[-1]["user"]


def test_a_draft_is_never_sent_to_another_user(client, db, w, fake):
    me, other = w["users"]["PM"], w["users"]["TESTER"]
    sid = me.post("/api/chat/sessions", json={}).json()["id"]
    aid = _pending(db, sid)
    store.set_partial(aid, "작성 중인 설명")
    try:
        assert me.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]["partial"] == "작성 중인 설명"
        assert other.get(f"/api/chat/sessions/{sid}").status_code == 404
        osid = other.post("/api/chat/sessions", json={}).json()["id"]
        assert "작성 중인 설명" not in json.dumps(other.get(f"/api/chat/sessions/{osid}").json(), ensure_ascii=False)
    finally:
        store.clear_partial(aid)
