"""Decision threads (PI-5): the same subject's decisions over time — certainty, changes, conflicts.
Read-only for the decision records; the only write is the user's certainty correction of one sentence."""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request
from app.intelligence import decisions as svc
from app.intelligence import engine
from app.models import DecisionThread, DecisionThreadItem, Meeting, Project

router = APIRouter(prefix="/api", tags=["decision-threads"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Certainty = Literal["CONFIRMED", "PROPOSED", "DEFERRED", "UNKNOWN"]


class ThreadItemOut(BaseModel):
    id: str
    source_ref: str
    meeting_id: str | None
    meeting_title: str | None = None
    meeting_date: date | None
    content: str
    evidence: str | None
    timestamp: str | None
    certainty: str
    certainty_label: str = ""
    certainty_by: str = "RULE"  # RULE | APPROVED | USER | AI
    certainty_why: str | None = None
    values: dict[str, list[str]] = {}
    is_current: bool = False


class ThreadEvent(BaseModel):
    kind: Literal["CHANGE", "CONFLICT"]
    from_ref: str
    to_ref: str
    from_: str | None = None
    to: str
    what: list[str]
    reason: str
    meeting_id: str | None
    meeting_date: str | None


class ThreadOut(BaseModel):
    id: str
    project_id: str
    topic: str
    state: str
    state_label: str
    change_count: int
    item_count: int
    first_date: date | None
    latest_date: date | None
    current: str | None  # the decision that stands (latest trusted confirmed one)
    needs: list[str]
    events: list[ThreadEvent]
    items: list[ThreadItemOut]
    updated_at: datetime


class ThreadList(BaseModel):
    threads: list[ThreadOut]
    counts: dict[str, int]
    pending_ai: int  # sentences waiting for the local LLM's suggestion


class CertaintyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    certainty: Certainty


def _out(db: DB, t: DecisionThread) -> ThreadOut:
    items, v = svc.thread_view(db, t)
    titles = {m.id: m.title for m in db.scalars(select(Meeting).where(Meeting.id.in_({i.meeting_id for i in items if i.meeting_id})))}
    outs = []
    for i in items:
        meta = i.values or {}  # the ORM column holds metadata; `values` of the output is only the compared values
        o = ThreadItemOut(id=i.id, source_ref=i.source_ref, meeting_id=i.meeting_id, meeting_title=titles.get(i.meeting_id or ""), meeting_date=i.meeting_date,
                          content=i.content, evidence=i.evidence, timestamp=i.timestamp, certainty=i.certainty,
                          certainty_label=svc.CERTAINTY_LABEL.get(i.certainty, i.certainty), certainty_by=meta.get("by", "RULE"), certainty_why=meta.get("why"),
                          values=meta.get("v", {}), is_current=i.source_ref == v["current_ref"])
        outs.append(o)
    current = next((o.content for o in outs if o.is_current), None)
    events = [ThreadEvent(**{("from_" if k == "from" else k): val for k, val in e.items()}) for e in v["events"]]
    return ThreadOut(id=t.id, project_id=t.project_id, topic=t.topic, state=v["state"], state_label=svc.STATE_LABEL.get(v["state"], v["state"]),
                     change_count=v["change_count"], item_count=len(outs), first_date=outs[0].meeting_date if outs else None,
                     latest_date=outs[-1].meeting_date if outs else None, current=current, needs=v["needs"], events=events, items=outs, updated_at=t.updated_at)


ORDER = {"CONFLICT": 0, "UNSETTLED": 1, "PROPOSED": 2, "DEFERRED": 3, "CONFIRMED": 4}


@router.get("/projects/{project_id}/decision-threads", response_model=ThreadList)
@access.policy("project.view")
def project_threads(
    project_id: Id,
    db: DB,
    state: Annotated[str | None, Query(pattern="^(CONFIRMED|CONFLICT|UNSETTLED|PROPOSED|DEFERRED)$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    changed_only: bool = False,
) -> ThreadList:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    engine.cached(db, project_id, "decision_threads", lambda: svc.rebuild(db, project_id))  # rebuilt only when the records changed
    rows = [_out(db, t) for t in db.scalars(select(DecisionThread).where(DecisionThread.project_id == project_id, DecisionThread.active.is_(True)))]
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.state] = counts.get(r.state, 0) + 1
    if state:
        rows = [r for r in rows if r.state == state]
    if changed_only:
        rows = [r for r in rows if r.change_count or r.events or r.item_count > 1]
    if q and q.strip():
        needle = q.strip().lower()
        rows = [r for r in rows if any(needle in (i.content + " " + (i.evidence or "")).lower() for i in r.items)]
    rows.sort(key=lambda r: (ORDER.get(r.state, 9), -(r.latest_date.toordinal() if r.latest_date else 0)))
    return ThreadList(threads=rows, counts=counts, pending_ai=len(svc._unchecked(db, project_id)))  # noqa: SLF001


@router.get("/decision-threads/{thread_id}", response_model=ThreadOut)
@access.policy("project.view")
def thread_detail(thread_id: Id, db: DB, request: Request) -> ThreadOut:
    t = db.get(DecisionThread, thread_id)
    if t is None:
        raise HTTPException(404, "결정 흐름을 찾을 수 없습니다.")
    access.require_on(db, request, "project.view", t.project_id, not_found="결정 흐름을 찾을 수 없습니다.", target=("decision_thread", t.id))  # SI-K
    return _out(db, t)


@router.post("/projects/{project_id}/decision-threads/rebuild", response_model=dict[str, int])
@access.policy("intel.manage")
def rebuild(project_id: Id, db: DB, request: Request) -> dict[str, int]:
    """Re-derives the threads now and queues the local-LLM suggestion for sentences the rules cannot judge."""
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    counts = svc.rebuild(db, project_id)
    svc.enqueue_ai_check(db, project_id)
    audit_request(db, request, "DECISION_THREADS_REBUILD", target_type="project", target_id=project_id, project_id=project_id, detail=counts)
    return counts


@router.patch("/decision-thread-items/{item_id}", response_model=ThreadOut)
@access.policy("intel.manage")
def set_certainty(item_id: Id, body: CertaintyIn, db: DB, request: Request) -> ThreadOut:
    """The user's judgement of whether this sentence was a final decision (it never edits the decision itself)."""
    it = db.get(DecisionThreadItem, item_id)
    if it is None:
        raise HTTPException(404, "결정 항목을 찾을 수 없습니다.")
    owner_thread = db.get(DecisionThread, it.thread_id)
    access.require_on(db, request, "intel.manage", owner_thread.project_id if owner_thread else None, not_found="결정 항목을 찾을 수 없습니다.",
                      target=("decision_thread_item", it.id))  # SI-K
    before = it.certainty
    svc.set_certainty(db, item_id, body.certainty, actor(request))
    it = db.get(DecisionThreadItem, item_id)  # the rebuild may have moved it to another thread row
    t = db.get(DecisionThread, it.thread_id) if it else None
    if t is None:
        raise HTTPException(409, "결정 흐름이 다시 만들어졌습니다. 새로 고친 뒤 확인하세요.")
    audit_request(db, request, "DECISION_CERTAINTY", target_type="decision_thread_item", target_id=item_id, project_id=t.project_id,
                  detail={"before": before, "after": body.certainty, "content": it.content[:200]})
    return _out(db, t)
