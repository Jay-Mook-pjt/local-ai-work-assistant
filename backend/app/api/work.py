"""Role-based workspace PHASE 5: one work item's screen — detail, work logs and the AI panel (services/work_detail.py).

Every route finds the item's project and checks it: a project the user cannot see answers 404, a missing permission
403 (worklog.write, ai.context). The AI panel answers through the existing chat pipeline (one answer at a time, local
LLM, [S#] sources) in a conversation fixed to the item's project.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import DB
from app.core import access
from app.core.security import audit_request, current_user
from app.db.session import SessionLocal
from app.schemas.chat import AskIn, ChatMessageOut
from app.services import work_detail as wd
from app.services.chat import store

router = APIRouter(tags=["work"])
Kind = Literal["WBS", "TASK", "DEFECT", "TEST"]
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class LogIn(BaseModel):
    kind: Literal["COMMENT", "WORK", "CODE_REF"] = "COMMENT"
    body: str = Field(default="", max_length=wd.BODY_MAX)
    ref_path: str | None = Field(default=None, max_length=wd.PATH_MAX)


def _user(request: Request):
    u = current_user(request)
    if u is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    return u


def _load(db, request: Request, kind: str, oid: str) -> wd.Target:
    try:
        return wd.load(db, _user(request), kind, oid)
    except wd.DetailError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/api/work/{kind}/{oid}")
@access.policy("login")
def work_detail(kind: Kind, oid: Id, db: DB, request: Request) -> dict:
    try:
        return wd.detail(db, _user(request), kind, oid, date.today())
    except wd.DetailError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/api/work/{kind}/{oid}/logs", status_code=status.HTTP_201_CREATED)
@access.policy("login")
def add_log(kind: Kind, oid: Id, body: LogIn, db: DB, request: Request) -> dict:
    t = _load(db, request, kind, oid)
    access.require(db, request, "worklog.write", t.project.id)
    try:
        lg = wd.add_log(db, _user(request), t, kind=body.kind, body=body.body, ref_path=body.ref_path)
    except wd.DetailError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "WORK_LOG_CREATE", target_type="work_log", target_id=lg.id, project_id=t.project.id,
                  detail={"object": f"{kind}:{oid}", "kind": lg.kind})
    return wd._log_out(lg, _user(request))


@router.delete("/api/work-logs/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("login")
def delete_log(log_id: Id, db: DB, request: Request) -> Response:
    try:
        lg = wd.remove_log(db, _user(request), log_id)
    except wd.DetailError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "WORK_LOG_DELETE", target_type="work_log", target_id=lg.id, project_id=lg.project_id,
                  detail={"object": f"{lg.object_type}:{lg.object_id}"})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/work/{kind}/{oid}/ai")
@access.policy("login")
def ai_session(kind: Kind, oid: Id, db: DB, request: Request) -> dict:
    """The user's own conversation about this item, if there is one (messages: GET /api/chat/sessions/{id})."""
    t = _load(db, request, kind, oid)
    s = store.work_session(db, _user(request).id, t.project.id, kind, oid, t.title, create=False)
    return {"session_id": s.id if s else None, "allowed": access.can(db, _user(request), "ai.context", t.project.id)}


@router.post("/api/work/{kind}/{oid}/ai", status_code=status.HTTP_202_ACCEPTED)
@access.policy("login")
def ai_ask(kind: Kind, oid: Id, body: AskIn, db: DB, request: Request, background: BackgroundTasks) -> dict:
    """Asks about this item. The answer is made after the request (poll GET /api/chat/sessions/{session_id})."""
    t = _load(db, request, kind, oid)
    access.require(db, request, "ai.context", t.project.id)
    s = store.work_session(db, _user(request).id, t.project.id, kind, oid, t.title, create=True)
    try:
        q, a = store.ask(db, s, body.content)
    except store.ChatError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    background.add_task(store.run, SessionLocal, a.id)
    return {"session_id": s.id, "question": ChatMessageOut.model_validate(q).model_dump(mode="json"),
            "answer": ChatMessageOut.model_validate(a).model_dump(mode="json")}
