"""SI-D API: WBS tree, items, dependencies, meeting-task links, baseline, history.

Permissions (app.core.access): wbs.edit (PM·PL) for structure and plans; an item's assignee may update its own
progress / status / actual dates (wbs.progress); wbs.baseline (PM) sets the first baseline and decides
baseline-change requests (through /api/approvals)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import EntityHistory, WbsItem
from app.services.si import SIError, wbs

router = APIRouter(tags=["wbs"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Kind = Literal["TASK", "MILESTONE"]
Status = Literal["NOT_STARTED", "IN_PROGRESS", "DONE", "ON_HOLD", "CANCELLED"]
wbs.register_approval()


def _err(exc: SIError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


class ItemFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    kind: Kind | None = None
    assignee_user_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    assignee_name: str | None = Field(default=None, max_length=200)
    phase_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    planned_start: date | None = None
    planned_end: date | None = None
    actual_start: date | None = None
    actual_end: date | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    status: Status | None = None
    weight: float | None = Field(default=None, gt=0, le=10000)

    @field_validator("description", "assignee_name")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class ItemIn(ItemFields):
    title: str = Field(min_length=1, max_length=300)
    parent_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    position: int | None = Field(default=None, ge=0, le=100000)


class MoveIn(BaseModel):
    parent_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    position: int | None = Field(default=None, ge=0, le=100000)


class DepIn(BaseModel):
    predecessor_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    successor_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    type: Literal["FS", "SS", "FF", "SF"] = "FS"
    lag_days: int = Field(default=0, ge=-wbs.MAX_LAG, le=wbs.MAX_LAG)


def _values(body: BaseModel) -> dict:
    v = body.model_dump(exclude_unset=True)
    for k in ("title", "kind", "status", "progress"):  # required columns: an explicit null means 'leave as is'
        if k in v and v[k] is None:
            v.pop(k)
    return v


def _item(db, request: Request, item_id: str, perm: str) -> WbsItem:
    try:
        it = wbs.get_item(db, item_id)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, it.project_id)
    return it


# ---- tree ----------------------------------------------------------------------------------------------


@router.get("/api/projects/{project_id}/wbs")
@access.policy("project.view")
def get_wbs(project_id: Hex, db: DB) -> dict:
    try:
        return wbs.view(db, project_id)
    except SIError as exc:
        raise _err(exc) from exc


@router.post("/api/projects/{project_id}/wbs", status_code=201)
@access.policy("wbs.edit")
def post_item(project_id: Hex, body: ItemIn, db: DB, request: Request) -> dict:
    access.require(db, request, "wbs.edit", project_id)
    try:
        it = wbs.create(db, project_id, _values(body), by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_CREATE", target_type="wbs_item", target_id=it.id, project_id=project_id, detail={"title": it.title})
    return {"id": it.id}


@router.patch("/api/wbs/{item_id}")
@access.policy("wbs.progress")
def patch_item(item_id: Hex, body: ItemFields, db: DB, request: Request) -> dict:
    """PM·PL change anything; the assignee may change only progress, status and actual dates of their own item."""
    try:
        it = wbs.get_item(db, item_id)
    except SIError as exc:
        raise _err(exc) from exc
    values = _values(body)
    user = current_user(request)
    if not access.can(db, user, "wbs.edit", it.project_id):
        own = it.assignee_user_id is not None and user is not None and it.assignee_user_id == user.id
        if not (own and set(values) <= set(wbs.SELF_FIELDS) and access.can(db, user, "wbs.progress", it.project_id)):
            access.require(db, request, "wbs.edit", it.project_id)  # 404 if invisible, else 403 + audit
    try:
        wbs.update(db, it, values, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_UPDATE", target_type="wbs_item", target_id=it.id, project_id=it.project_id,
                  detail={k: (v.isoformat() if isinstance(v, date) else v) for k, v in values.items()})
    return {"id": it.id}


@router.delete("/api/wbs/{item_id}", status_code=204)
@access.policy("wbs.edit")
def delete_item(item_id: Hex, db: DB, request: Request) -> None:
    it = _item(db, request, item_id, "wbs.edit")
    try:
        wbs.delete(db, it, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_DELETE", target_type="wbs_item", target_id=it.id, project_id=it.project_id, detail={"title": it.title})


@router.post("/api/wbs/{item_id}/move")
@access.policy("wbs.edit")
def move_item(item_id: Hex, body: MoveIn, db: DB, request: Request) -> dict:
    it = _item(db, request, item_id, "wbs.edit")
    try:
        wbs.move(db, it, parent_id=body.parent_id, position=body.position, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_MOVE", target_type="wbs_item", target_id=it.id, project_id=it.project_id,
                  detail={"parent_id": body.parent_id, "position": body.position})
    return {"id": it.id}


@router.get("/api/wbs/{item_id}/history")
@access.policy("project.view")
def item_history(item_id: Hex, db: DB, request: Request) -> list[dict]:
    it = _item(db, request, item_id, "project.view")
    rows = db.scalars(select(EntityHistory).where(EntityHistory.target_type == "WBS", EntityHistory.target_id == it.id).order_by(EntityHistory.at.desc()).limit(300))
    return [{"id": h.id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value, "changed_by": h.changed_by, "source": h.source,
             "at": h.at.isoformat()} for h in rows]


# ---- dependencies --------------------------------------------------------------------------------------


@router.post("/api/projects/{project_id}/wbs-dependencies", status_code=201)
@access.policy("wbs.edit")
def post_dependency(project_id: Hex, body: DepIn, db: DB, request: Request) -> dict:
    access.require(db, request, "wbs.edit", project_id)
    try:
        d = wbs.add_dependency(db, project_id, predecessor_id=body.predecessor_id, successor_id=body.successor_id, dep_type=body.type,
                               lag_days=body.lag_days, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_DEPENDENCY_ADD", target_type="wbs_dependency", target_id=d.id, project_id=project_id,
                  detail={"predecessor_id": d.predecessor_id, "successor_id": d.successor_id, "type": d.dep_type, "lag_days": d.lag_days})
    return {"id": d.id}


@router.delete("/api/wbs-dependencies/{dep_id}", status_code=204)
@access.policy("wbs.edit")
def delete_dependency(dep_id: Hex, db: DB, request: Request) -> None:
    from app.models import WbsDependency  # noqa: PLC0415

    d = db.get(WbsDependency, dep_id)
    if d is None or d.deleted_at is not None:
        raise HTTPException(404, "선후행을 찾을 수 없습니다.")
    access.require(db, request, "wbs.edit", d.project_id)
    wbs.delete_dependency(db, dep_id, by=actor(request))
    audit_request(db, request, "WBS_DEPENDENCY_DELETE", target_type="wbs_dependency", target_id=dep_id, project_id=d.project_id)


# ---- meeting tasks -------------------------------------------------------------------------------------


@router.get("/api/wbs/{item_id}/tasks")
@access.policy("project.view")
def item_tasks(item_id: Hex, db: DB, request: Request) -> list[dict]:
    it = _item(db, request, item_id, "project.view")
    return wbs.linked_tasks(db, it)


@router.post("/api/wbs/{item_id}/tasks/{task_id}", status_code=201)
@access.policy("wbs.edit")
def link_task(item_id: Hex, task_id: Hex, db: DB, request: Request) -> dict:
    it = _item(db, request, item_id, "wbs.edit")
    try:
        wbs.link_task(db, it, task_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_TASK_LINK", target_type="wbs_item", target_id=it.id, project_id=it.project_id, detail={"task_id": task_id})
    return {"wbs_item_id": it.id, "task_id": task_id}


@router.delete("/api/wbs/{item_id}/tasks/{task_id}", status_code=204)
@access.policy("wbs.edit")
def unlink_task(item_id: Hex, task_id: Hex, db: DB, request: Request) -> None:
    it = _item(db, request, item_id, "wbs.edit")
    try:
        wbs.unlink_task(db, it, task_id, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "WBS_TASK_UNLINK", target_type="wbs_item", target_id=it.id, project_id=it.project_id, detail={"task_id": task_id})


# ---- baseline ------------------------------------------------------------------------------------------


@router.post("/api/projects/{project_id}/wbs/baseline")
@access.policy("wbs.edit")
def post_baseline(project_id: Hex, db: DB, request: Request) -> dict:
    """First time: sets the baseline (PM). Afterwards: an approval request for the differing items (PM·PL may request)."""
    access.require(db, request, "wbs.edit", project_id)
    try:
        out = wbs.set_or_request_baseline(db, project_id, by=actor(request),
                                          direct_allowed=access.can(db, current_user(request), "wbs.baseline", project_id))
    except SIError as exc:
        raise _err(exc) from exc
    if out["mode"] == "SET":
        audit_request(db, request, "WBS_BASELINE_SET", target_type="project", target_id=project_id, project_id=project_id, detail={"count": out["count"]})
    return out


@router.get("/api/projects/{project_id}/wbs/baseline-diff")
@access.policy("project.view")
def baseline_diff(project_id: Hex, db: DB) -> dict:
    try:
        return {"items": wbs._baseline_diff(db, project_id)}  # noqa: SLF001
    except SIError as exc:
        raise _err(exc) from exc
