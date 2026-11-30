"""Project risk signals (PI-7). Read-only for the project's records; the user's only writes are dismissing a
signal, the thresholds, and asking the local LLM for a summary (run by the worker)."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request
from app.intelligence import risk as svc
from app.models import Project, RiskSignal
from app.services import background_jobs

router = APIRouter(prefix="/api", tags=["risks"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


class Evidence(BaseModel):
    meeting_id: str | None = None
    meeting_title: str | None = None
    date: str | None = None
    text: str = ""
    timestamp: str | None = None


class SignalOut(BaseModel):
    id: str
    signal_type: str
    type_label: str
    level: str
    level_label: str
    status: str
    target_type: str | None
    target_ref: str | None
    subject: str
    summary: str
    value: int
    unit: str
    measure: str  # what the value counts
    threshold: dict[str, Any]  # the low / medium / high values it was compared with
    undetermined_reason: str | None
    link: str | None
    metrics: dict[str, Any]
    evidence: list[Evidence]
    first_seen: datetime
    last_seen: datetime


class SummaryOut(BaseModel):
    text: str
    refs: list[str]
    model: str
    created_at: str
    stale: bool


class RiskList(BaseModel):
    project_id: str
    today: date
    judged: bool
    meetings_held: int
    min_meetings: int
    overall: dict[str, Any]
    signals: list[SignalOut]
    counts: dict[str, int]  # OPEN signals per type
    dismissed: int
    summary: SummaryOut | None
    summary_job: dict[str, Any] | None


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["OPEN", "DISMISSED"]


class Level(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    low: int
    medium: int
    high: int


class ThresholdsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_meetings: int = svc.DEFAULTS["min_meetings"]
    REPEATED_ISSUE: Level | None = None
    REPEATED_RESCHEDULE: Level | None = None
    LONG_OPEN: Level | None = None
    NO_ASSIGNEE: Level | None = None
    LONG_UNDECIDED: Level | None = None
    REPEATED_DELAY: Level | None = None
    CONFLICTING_REQUIREMENT: Level | None = None
    SCHEDULE_DELAY: Level | None = None
    DELIVERABLE_OVERDUE: Level | None = None
    DELIVERABLE_MISSING: Level | None = None
    TRACE_GAP: Level | None = None


class ThresholdsOut(BaseModel):
    values: dict[str, Any]
    defaults: dict[str, Any]
    labels: dict[str, str]
    units: dict[str, str]
    measures: dict[str, str]


def _signal(r: RiskSignal, t: dict) -> SignalOut:
    m = dict(r.metrics or {})
    return SignalOut(id=r.id, signal_type=r.signal_type, type_label=svc.LABEL.get(r.signal_type, r.signal_type), level=r.level,
                     level_label=svc.LEVEL_LABEL.get(r.level, r.level), status=r.status, target_type=r.target_type, target_ref=r.target_ref,
                     subject=m.pop("subject", ""), summary=r.summary, value=int(m.get("value") or 0), unit=svc.UNIT.get(r.signal_type, ""),
                     measure=svc.MEASURE.get(r.signal_type, ""), threshold={k: t[r.signal_type][k] for k in svc.LEVELS_KEYS} if r.signal_type in t else {},
                     undetermined_reason=m.pop("undetermined", None), link=m.pop("link", None), metrics=m,
                     evidence=[Evidence(**e) for e in (r.evidence or [])], first_seen=r.first_seen, last_seen=r.last_seen)


ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "UNDETERMINED": 3}


@router.get("/projects/{project_id}/risks", response_model=RiskList)
@access.policy("project.view")
def project_risks(
    project_id: Id,
    db: DB,
    status: Annotated[str, Query(pattern="^(OPEN|DISMISSED|GONE|ALL)$")] = "OPEN",
    type: Annotated[str | None, Query(pattern="^(" + "|".join(svc.TYPES) + ")$")] = None,  # noqa: A002
) -> RiskList:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    today = date.today()
    facts = svc.refresh(db, project_id, today)
    t = svc.thresholds(db)
    rows = list(db.scalars(select(RiskSignal).where(RiskSignal.project_id == project_id)))
    counts: dict[str, int] = {}
    for r in rows:
        if r.status == "OPEN":
            counts[r.signal_type] = counts.get(r.signal_type, 0) + 1
    shown = [r for r in rows if (status == "ALL" or r.status == status) and (type is None or r.signal_type == type)]
    shown.sort(key=lambda r: (ORDER.get(r.level, 9), -int((r.metrics or {}).get("value") or 0)))
    s = svc.stored_summary(db, project_id, rows)
    job = svc.latest_job(db, project_id)
    return RiskList(project_id=project_id, today=today, judged=facts["judged"], meetings_held=facts["meetings_held"], min_meetings=facts["min_meetings"],
                    overall=svc.overall(rows, facts), signals=[_signal(r, t) for r in shown], counts=counts,
                    dismissed=sum(1 for r in rows if r.status == "DISMISSED"), summary=SummaryOut(**{k: s[k] for k in SummaryOut.model_fields}) if s else None,
                    summary_job=background_jobs.summary(job) if job else None)


@router.patch("/risk-signals/{signal_id}", response_model=SignalOut)
@access.policy("intel.manage")
def set_signal_status(signal_id: Id, body: StatusIn, db: DB, request: Request) -> SignalOut:
    """The user dismisses a signal (it stays dismissed unless its level rises) or restores it."""
    sig = db.get(RiskSignal, signal_id)
    if sig is None:
        raise HTTPException(404, "위험 신호를 찾을 수 없습니다.")
    access.require_on(db, request, "intel.manage", sig.project_id, not_found="위험 신호를 찾을 수 없습니다.", target=("risk_signal", sig.id))  # SI-K
    try:
        r = svc.set_status(db, signal_id, body.status, actor(request))
    except svc.RiskError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "RISK_SIGNAL_STATUS", target_type="risk_signal", target_id=r.id,
                  detail={"status": body.status, "type": r.signal_type, "level": r.level, "project_id": r.project_id})
    return _signal(r, svc.thresholds(db))


@router.post("/projects/{project_id}/risks/summary", status_code=202)
@access.policy("intel.manage")
def request_summary(project_id: Id, db: DB, request: Request) -> dict[str, Any]:
    """Queues the local LLM summary (worker). Only OPEN signals with a level are summarised."""
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    svc.refresh(db, project_id)
    try:
        job = svc.enqueue_summary(db, project_id, actor(request))
    except svc.RiskError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "RISK_SUMMARY_REQUEST", target_type="project", target_id=project_id, detail={"job_id": job.id})
    return background_jobs.summary(job)


def _thresholds_out(values: dict) -> ThresholdsOut:
    return ThresholdsOut(values=values, defaults=svc.validate({}), labels=svc.LABEL, units=svc.UNIT, measures=svc.MEASURE)


@router.get("/settings/risk", response_model=ThresholdsOut)
@access.policy("login")
def get_thresholds(db: DB) -> ThresholdsOut:
    return _thresholds_out(svc.thresholds(db))


@router.put("/settings/risk", response_model=ThresholdsOut)
@access.policy("admin")
def put_thresholds(body: ThresholdsIn, db: DB, request: Request) -> ThresholdsOut:
    raw = {k: (v.model_dump() if isinstance(v, BaseModel) else v) for k, v in body.model_dump(exclude_none=True).items()}
    try:
        old, new = svc.save_thresholds(db, raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    resynced = 0
    if old["REPEATED_DELAY"]["low"] != new["REPEATED_DELAY"]["low"]:
        # the PI-3 'repeated unfinished' findings use this value: re-check every project with the new one (rules only, no LLM)
        from app.intelligence import rules  # noqa: PLC0415

        for pid in db.scalars(select(Project.id)):
            rules.sync_project(db, pid)
            resynced += 1
    audit_request(db, request, "SETTINGS_UPDATE", target_type="setting", target_id=svc.SETTING,
                  detail={"changed": {k: new[k] for k in new if new[k] != old.get(k)}, "rules_rechecked_projects": resynced})
    return _thresholds_out(new)
