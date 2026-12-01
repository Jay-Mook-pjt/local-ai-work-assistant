"""Role-based workspace PHASE 6: development support (services/dev_assist.py) and the project's technical environment
(services/tech_env.py).

* GET/PUT /api/projects/{project_id}/tech-env — read: project.view; write: techenv.edit (PM / PL).
* POST /api/dev/assist — a request to one of the five tools; the answer is made after the request (poll
  GET /api/chat/sessions/{session_id}). Needs ai.context in the project. Each request is its own conversation.
* GET /api/dev/history — the user's own development-support requests (newest first).
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.db.session import SessionLocal
from app.models import ChatSession, Project, ProjectTechEnv
from app.schemas.chat import ChatMessageOut
from app.services import dev_assist as da
from app.services import tech_env
from app.services import work_detail as wd
from app.services.chat import store

router = APIRouter(tags=["dev"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class TechEnvIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: str | None = Field(default=None, max_length=100)
    version: str | None = Field(default=None, max_length=100)
    framework: str | None = Field(default=None, max_length=200)
    runtime: str | None = Field(default=None, max_length=100)
    database: str | None = Field(default=None, max_length=100)
    os: str | None = Field(default=None, max_length=100)
    platform: str | None = Field(default=None, max_length=200)
    network: str | None = Field(default=None, max_length=200)
    conventions: str | None = Field(default=None, max_length=4000)
    approved_libraries: list[Annotated[str, Field(max_length=100)]] | None = Field(default=None, max_length=50)


class AssistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    mode: Literal["CODE_DRAFT", "CODE_REVIEW", "ERROR_LOG", "TEST_CASES", "SIMILAR"]
    request: str = Field(default="", max_length=da.REQUEST_MAX)
    material: str = Field(default="", max_length=da.MATERIAL_MAX)
    work_kind: Literal["WBS", "TASK", "DEFECT", "TEST"] | None = None
    work_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


@router.get("/api/projects/{project_id}/tech-env")
@access.policy("project.view")
def get_tech_env(project_id: Hex, db: DB, request: Request) -> dict:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    out = tech_env.out(db.get(ProjectTechEnv, project_id), project_id)
    out["can_edit"] = access.can(db, current_user(request), "techenv.edit", project_id)
    return out


@router.put("/api/projects/{project_id}/tech-env")
@access.policy("techenv.edit")
def put_tech_env(project_id: Hex, body: TechEnvIn, db: DB, request: Request) -> dict:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    try:
        env = tech_env.save(db, project_id, body.model_dump(exclude_unset=True), by=actor(request))
    except tech_env.TechEnvError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "TECH_ENV_UPDATE", target_type="project", target_id=project_id, project_id=project_id,
                  detail={"fields": sorted(body.model_fields_set)})
    out = tech_env.out(env, project_id)
    out["can_edit"] = True
    return out


@router.post("/api/dev/assist", status_code=status.HTTP_202_ACCEPTED)
@access.policy("login")
def assist(body: AssistIn, db: DB, request: Request, background: BackgroundTasks) -> dict:
    user = current_user(request)
    pr = db.get(Project, body.project_id)
    if pr is None or not access.can(db, user, "project.view", pr.id):
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    access.require(db, request, "ai.context", pr.id)
    req, material = body.request.strip(), body.material.strip()
    if body.mode in da.NEEDS_MATERIAL and not material:
        raise HTTPException(422, "검토할 코드를 붙여 넣으세요." if body.mode == "CODE_REVIEW" else "분석할 오류 로그를 붙여 넣으세요.")
    work = None
    if body.work_kind and body.work_id:
        try:
            t = wd.load(db, user, body.work_kind, body.work_id)
        except wd.DetailError as exc:
            raise HTTPException(exc.status_code, str(exc)) from exc
        if t.project.id != pr.id:
            raise HTTPException(422, "같은 프로젝트의 업무만 연결할 수 있습니다.")
        work = {"kind": body.work_kind, "id": body.work_id, "title": t.title}
    if not req and not material and not work:
        raise HTTPException(422, "요청 내용을 적으세요.")
    if not req:
        req = f"{da.MODES[body.mode]}" + (f" — {work['title']}" if work else "")
    material, masked = da.redact(material)
    req, masked2 = da.redact(req)
    s = ChatSession(user_id=user.id, project_id=pr.id, title=f"{da.MODES[body.mode]}: {req}"[:200], context_type="DEV", context_id=None)
    db.add(s)
    db.commit()
    try:
        q, a = store.ask(db, s, da.compose(body.mode, req, material), dev={"mode": body.mode, "work": work, "masked": masked + masked2})
    except store.ChatError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    background.add_task(store.run, SessionLocal, a.id)
    audit_request(db, request, "DEV_ASSIST", target_type="chat_session", target_id=s.id, project_id=pr.id, detail={"mode": body.mode, "masked": masked + masked2})
    return {"session_id": s.id, "masked": masked + masked2, "question": ChatMessageOut.model_validate(q).model_dump(mode="json"),
            "answer": ChatMessageOut.model_validate(a).model_dump(mode="json")}


@router.get("/api/dev/history")
@access.policy("login")
def history(db: DB, request: Request, project: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> list[dict]:
    user = current_user(request)
    q = select(ChatSession).where(ChatSession.user_id == user.id, ChatSession.context_type == "DEV")
    if project:
        q = q.where(ChatSession.project_id == project)
    sessions = list(db.scalars(q.order_by(ChatSession.created_at.desc()).limit(50)))
    out = []
    for s in sessions:
        msgs = store.messages(db, s.id)
        qm = next((m for m in msgs if m.role == "user"), None)
        am = next((m for m in msgs if m.role == "assistant"), None)
        mode = (qm.scope or {}).get("mode") if qm else None
        out.append({"session_id": s.id, "title": s.title, "project_id": s.project_id, "mode": mode, "mode_label": da.MODES.get(mode or "", mode),
                    "status": am.status if am else None, "created_at": s.created_at.isoformat()})
    return out
