"""Role-based workspace PHASE 8: my own work reports (daily / weekly). Viewing, editing, versions, submitting (= the
existing finalize), exporting and deleting use /api/reports/{id}; a personal report's rules are in report.service.allowed:
only its owner writes it, and the PM / PL of its project read it once it is submitted."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DB
from app.api.reports import _out
from app.core import access
from app.core.security import audit_request, current_user
from app.models import Project, Report
from app.schemas.report import ReportOut
from app.services.report import ReportError, service

router = APIRouter(prefix="/api/me/reports", tags=["reports"])


class MyReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["DAILY_PERSONAL", "WEEKLY_PERSONAL"]
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")  # none = every project I may report on
    period_start: date | None = None
    period_end: date | None = None


@router.get("", response_model=list[ReportOut])
@access.policy("login")
def my_reports(db: DB, request: Request) -> list[ReportOut]:
    user = current_user(request)
    rows = list(db.scalars(select(Report).where(Report.owner_user_id == user.id).order_by(Report.created_at.desc()).limit(200)))
    return _out(db, rows, user=user)


@router.post("", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED)
@access.policy("login")
def create(body: MyReportIn, db: DB, request: Request) -> ReportOut:
    """Creates my report and queues its draft (my records only); poll GET /api/reports/{id} until generation is READY."""
    user = current_user(request)
    if body.project_id:
        if db.get(Project, body.project_id) is None or not access.can(db, user, "project.view", body.project_id):
            raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
        access.require(db, request, "myreport.create", body.project_id)
        pids = [body.project_id]
    else:
        vis = access.Visible(db, user)
        q = select(Project).where(Project.status != "ARCHIVED").order_by(Project.name)
        if not vis.all:
            q = q.where(Project.id.in_(sorted(vis.projects or [])))
        pids = [p.id for p in db.scalars(q) if access.can(db, user, "myreport.create", p.id) and (vis.all is False or access.project_role(db, user, p.id))]
        if not pids:
            raise HTTPException(403, "업무보고를 쓸 수 있는 프로젝트가 없습니다. 프로젝트 구성원으로 등록되어야 합니다.")
    try:
        r = service.create_personal(db, kind=body.kind, user=user, project_ids=pids, period_start=body.period_start, period_end=body.period_end)
    except ReportError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit_request(db, request, "MY_REPORT_CREATE", target_type="report", target_id=r.id, project_id=r.project_id, detail={"kind": r.kind, "projects": len(pids)})
    return _out(db, [r], user=user)[0]
