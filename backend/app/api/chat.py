"""Personal AI chat API (PHASE G). Sessions are private to the logged-in user."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import audit_request, current_user
from app.db.session import SessionLocal
from app.models import ChatSession, Project, User
from app.schemas.chat import AskIn, AskOut, ChatMessageOut, ChatSessionDetail, ChatSessionIn, ChatSessionOut, ChatSessionUpdate
from app.services.chat import events, store, visibility

router = APIRouter(prefix="/api/chat", tags=["chat"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _uid(request: Request) -> str:
    u = current_user(request)
    if u is None:  # the auth middleware already refuses anonymous requests
        raise HTTPException(401, "로그인이 필요합니다.")
    return u.id


def _err(exc: store.ChatError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _out(db: DB, sessions: list[ChatSession], model=ChatSessionOut, request: Request | None = None) -> list:
    pids = {s.project_id for s in sessions if s.project_id}
    names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    hidden = visibility.hidden_sessions(db, current_user(request), sessions) if request is not None else set()
    out = []
    for s in sessions:
        o = model.model_validate(s)
        o.project_hidden = s.id in hidden
        o.project_name = None if o.project_hidden else names.get(s.project_id)  # a project the user no longer sees is not named
        out.append(o)
    return out


def _messages(db: DB, request: Request, s: ChatSession) -> list[ChatMessageOut]:
    return _messages_for(db, current_user(request), s)


def _messages_for(db, user, s: ChatSession) -> list[ChatMessageOut]:
    """The conversation as the user may see it now (services/chat/visibility.py)."""
    visible = access.visible_project_ids(db, user)
    store.recover_orphans(db, s.id)  # PHASE 2: a PENDING answer nobody works on does not stay PENDING
    out, cache = [], {}
    for x in visibility.present(db, user, s, store.messages(db, s.id)):
        o = ChatMessageOut.model_validate(x.message)
        o.scope = visibility.visible_scope(o.scope, visible)
        o.provenance_unknown = x.unknown
        if x.withheld:
            o.withheld_reason = x.withheld
            o.content, o.general_knowledge, o.notes, o.sources, o.scope = "", None, [], [], None  # scope may name a work item, too
        else:
            o.sources = visibility.shown_sources(db, o.sources, cache)
        if x.message.status == "PENDING" and x.message.role == "assistant":
            o.queue_ahead = store.queue_ahead(db, x.message)
            o.partial = store.partial(x.message.id)  # PHASE 3: the draft of a general explanation, for polling screens
        out.append(o)
    return out


def _load(db: DB, request: Request, session_id: str) -> ChatSession:
    try:
        return store.get_session(db, session_id, _uid(request))
    except store.ChatError as exc:
        raise _err(exc) from exc


@router.post("/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
@access.policy("login")
def create_session(body: ChatSessionIn, db: DB, request: Request) -> ChatSessionOut:
    if body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "project.view", body.project_id)  # SI-K: a conversation is scoped only to a visible project
    try:
        return _out(db, [store.create_session(db, _uid(request), body.project_id, body.title)])[0]
    except store.ChatError as exc:
        raise _err(exc) from exc


@router.get("/sessions", response_model=list[ChatSessionOut])
@access.policy("login")
def list_sessions(db: DB, request: Request) -> list[ChatSessionOut]:
    return _out(db, store.list_sessions(db, _uid(request)), request=request)


@router.get("/sessions/{session_id}", response_model=ChatSessionDetail)
@access.policy("login")
def get_session(session_id: Id, db: DB, request: Request) -> ChatSessionDetail:
    s = _load(db, request, session_id)
    out = _out(db, [s], ChatSessionDetail, request=request)[0]
    out.messages = _messages(db, request, s)
    return out


@router.get("/sessions/{session_id}/events")
@access.policy("login")
def session_events(session_id: Id, db: DB, request: Request) -> StreamingResponse:
    """PHASE 3: Server-Sent Events for the answer in progress (services/chat/events.py). Ends when it is done."""
    s = _load(db, request, session_id)
    uid = s.user_id

    def present(dbs, sess: ChatSession) -> list[dict]:
        return [m.model_dump(mode="json") for m in _messages_for(dbs, dbs.get(User, uid), sess)]

    db.close()  # the stream opens its own short sessions
    return StreamingResponse(events.stream(SessionLocal, session_id, uid, present=present), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.patch("/sessions/{session_id}", response_model=ChatSessionOut)
@access.policy("login")
def update_session(session_id: Id, body: ChatSessionUpdate, db: DB, request: Request) -> ChatSessionOut:
    s = _load(db, request, session_id)
    if "project_id" in body.model_fields_set and body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "project.view", body.project_id)
    try:
        store.update_session(db, s, title=body.title, project_id=body.project_id, fields=body.model_fields_set)
    except store.ChatError as exc:
        raise _err(exc) from exc
    return _out(db, [s], request=request)[0]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("login")
def delete_session(session_id: Id, db: DB, request: Request) -> Response:
    s = _load(db, request, session_id)
    title = s.title
    db.delete(s)
    db.commit()
    audit_request(db, request, "DELETE", target_type="chat_session", target_id=session_id, detail={"title": title})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/{session_id}/messages", response_model=AskOut, status_code=status.HTTP_202_ACCEPTED)
@access.policy("login")
def ask(session_id: Id, body: AskIn, db: DB, request: Request, background: BackgroundTasks) -> AskOut:
    """Saves the question and starts the answer; poll GET /sessions/{id} until it is no longer PENDING."""
    s = _load(db, request, session_id)
    try:
        q, a = store.ask(db, s, body.content)
    except store.ChatError as exc:
        raise _err(exc) from exc
    background.add_task(store.run, SessionLocal, a.id)
    return AskOut(question=ChatMessageOut.model_validate(q), answer=ChatMessageOut.model_validate(a))


# ---- Conversational assistant PHASE 2: stop and retry ------------------------------------------------------------------------------


MsgId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.post("/messages/{message_id}/cancel", response_model=ChatMessageOut)
@access.policy("login")
def cancel_answer(message_id: MsgId, db: DB, request: Request) -> ChatMessageOut:
    """Stops my answer: if it waits, it never starts; if the model is writing, the Ollama call is closed."""
    try:
        _, m = store.own_answer(db, message_id, _uid(request))
        store.cancel(db, m)
    except store.ChatError as exc:
        raise _err(exc) from exc
    return ChatMessageOut.model_validate(m)


@router.post("/messages/{message_id}/retry", response_model=ChatMessageOut, status_code=status.HTTP_202_ACCEPTED)
@access.policy("login")
def retry_answer(message_id: MsgId, db: DB, request: Request, background: BackgroundTasks) -> ChatMessageOut:
    """Makes a failed or stopped answer again in the same place (same question, permissions checked again)."""
    try:
        s, m = store.own_answer(db, message_id, _uid(request))
        store.retry(db, s, m)
    except store.ChatError as exc:
        raise _err(exc) from exc
    background.add_task(store.run, SessionLocal, m.id)
    return ChatMessageOut.model_validate(m)
