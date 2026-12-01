"""Reports API (PHASE H): AI drafts from the user's records, versioned edits, DOCX/PDF export."""

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import Meeting, Project, Report, ReportTemplate, User
from app.schemas.report import RegenerateIn, ReportCreate, ReportDetail, ReportEdit, ReportOut, VersionOut, VersionSummary
from app.services.report import ReportError, export, service, templates
from app.services.report.kinds import KINDS

router = APIRouter(prefix="/api/reports", tags=["reports"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf"}


def _err(exc: ReportError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _out(db: DB, reports: list[Report], model=ReportOut, user=None) -> list:
    pids = {r.project_id for r in reports if r.project_id}
    owners = {r.owner_user_id for r in reports if r.owner_user_id}
    onames = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(owners)))} if owners else {}
    names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    tids = {r.template_id for r in reports if r.template_id}
    tnames = dict(db.execute(select(ReportTemplate.id, ReportTemplate.name).where(ReportTemplate.id.in_(tids))).all()) if tids else {}
    out = []
    for r in reports:
        o = model.model_validate(r)
        o.kind_label = KINDS[r.kind].label
        o.project_name = names.get(r.project_id)
        o.template_name = tnames.get(r.template_id or "")
        o.owner_name = onames.get(r.owner_user_id or "")
        if user is not None:  # PHASE 8: what this user may do (the screens show only these actions)
            o.can_edit = service.allowed(db, user, r, "report.create")
            o.can_finalize = service.allowed(db, user, r, "report.finalize")
        out.append(o)
    return out


NOT_FOUND = "보고서를 찾을 수 없습니다."


def _load(db: DB, report_id: str, request: Request, perm: str = "project.view") -> Report:
    """SI-K: the permission in every project the report covers (a meeting report: its meeting)."""
    try:
        r = service.get(db, report_id)
    except ReportError as exc:
        raise _err(exc) from exc
    user = current_user(request)
    if service.allowed(db, user, r, perm):
        return r
    status = 403 if service.allowed(db, user, r, "project.view") else 404
    audit_request(db, request, "ACCESS_DENIED", target_type="report", target_id=r.id, project_id=r.project_id,
                  detail={"permission": perm, "path": request.url.path, "method": request.method, "status": status})
    raise HTTPException(status, f"이 작업 권한이 없습니다 ({access.PERMISSION_LABEL[perm]})." if status == 403 else NOT_FOUND)


def _check_create(db: DB, request: Request, body: ReportCreate) -> None:
    """SI-K: report.create in the report's project(s), or on its meeting. A non-admin's 'all projects' becomes the
    projects they may report on (stored explicitly, so the report never reads others)."""
    user = current_user(request)
    if access.is_admin(user):
        return
    k = KINDS[body.kind]
    if k.scope == "MEETING":
        m = db.get(Meeting, body.meeting_id) if body.meeting_id else None
        if m is not None:
            access.require_on(db, request, "report.create", m.project_id, m.created_by, not_found="회의를 찾을 수 없습니다.", target=("meeting", m.id))
        return
    pids = [body.project_id] if body.project_id else list(body.project_ids or [])
    for pid in pids:
        if db.get(Project, pid) is not None:
            access.require(db, request, "report.create", pid)
    if not pids and k.scope == "MULTI":
        vis = access.Visible(db, user)
        mine = [p.id for p in db.scalars(select(Project).where(Project.id.in_(sorted(vis.projects or [])), Project.status != "ARCHIVED").order_by(Project.name))
                if access.can(db, user, "report.create", p.id)]
        if not mine:
            raise HTTPException(403, "보고서를 만들 수 있는 프로젝트가 없습니다. 프로젝트의 PM·PL만 보고서를 만들 수 있습니다.")
        body.project_ids = mine


def _detail(db: DB, r: Report, n: int | None = None, user=None) -> ReportDetail:
    out = _out(db, [r], ReportDetail, user)[0]
    v = service.version(db, r, n)
    out.version = VersionOut.model_validate(v) if v else None
    return out


@router.get("/kinds")
@access.policy("login")
def kinds() -> list[dict]:
    return [{"kind": k, "label": v.label, "scope": v.scope, "needs_topic": v.needs_topic, "sections": [t for _, t in v.sections], "si": v.si,
             "section_keys": [{"key": key, "title": t} for key, t in v.sections]} for k, v in KINDS.items() if v.scope != "PERSONAL"]  # PHASE 8: /api/me/reports


@router.post("", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED)
@access.policy("report.create")
def create(body: ReportCreate, db: DB, request: Request) -> ReportOut:
    """Creates the report and queues its AI draft; poll GET /api/reports/{id} until generation is READY."""
    _check_create(db, request, body)
    try:
        r = service.create(db, by=actor(request), **body.model_dump())
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_CREATE", target_type="report", target_id=r.id, project_id=r.project_id, detail={"kind": r.kind, "title": r.title})
    return _out(db, [r], user=current_user(request))[0]


@router.get("", response_model=list[ReportOut])
@access.policy("login")
def listing(db: DB, request: Request, project: Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")] = None,
            kind: Annotated[str | None, Query(pattern=r"^(WEEKLY|MONTHLY|PROJECT|MEETING|TECH|ISSUE|TASK_RESULT|CHANGE|TEST|DELIVERABLE|COMPLETION|DAILY_PERSONAL|WEEKLY_PERSONAL)$")] = None,
            status_: Annotated[str | None, Query(alias="status", pattern=r"^(DRAFT|FINAL)$")] = None) -> list[ReportOut]:
    return _out(db, service.listing(db, project=project, kind=kind, status=status_, visible=access.Visible(db, current_user(request))),
                user=current_user(request))


@router.get("/{report_id}", response_model=ReportDetail)
@access.policy("project.view")
def detail(report_id: Id, db: DB, request: Request) -> ReportDetail:
    return _detail(db, _load(db, report_id, request), user=current_user(request))


@router.get("/{report_id}/versions", response_model=list[VersionSummary])
@access.policy("project.view")
def versions(report_id: Id, db: DB, request: Request) -> list[VersionSummary]:
    return [VersionSummary.model_validate(v) for v in service.versions(db, _load(db, report_id, request))]


@router.get("/{report_id}/versions/{n}", response_model=ReportDetail)
@access.policy("project.view")
def version_detail(report_id: Id, n: Annotated[int, Path(ge=1)], db: DB, request: Request) -> ReportDetail:
    r = _load(db, report_id, request)
    out = _detail(db, r, n, user=current_user(request))
    if out.version is None:
        raise HTTPException(404, "해당 버전을 찾을 수 없습니다.")
    return out


@router.put("/{report_id}", response_model=ReportDetail)
@access.policy("report.create")
def edit(report_id: Id, body: ReportEdit, db: DB, request: Request) -> ReportDetail:
    """A user edit is saved as a new version (the AI draft and earlier edits stay in the history)."""
    r = _load(db, report_id, request, "report.create")
    try:
        v = service.edit(db, r, sections=[s.model_dump() for s in body.sections], title=body.title, note=body.note, base_version=body.base_version,
                         by=actor(request))
    except ReportError as exc:
        db.rollback()
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_EDIT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version})
    return _detail(db, r, user=current_user(request))


@router.post("/{report_id}/versions/{n}/restore", response_model=ReportDetail)
@access.policy("report.create")
def restore(report_id: Id, n: Annotated[int, Path(ge=1)], db: DB, request: Request) -> ReportDetail:
    r = _load(db, report_id, request, "report.create")
    try:
        v = service.restore(db, r, n, actor(request))
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_EDIT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version, "restored_from": n})
    return _detail(db, r, user=current_user(request))


@router.post("/{report_id}/regenerate", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED)
@access.policy("report.create")
def regenerate(report_id: Id, body: RegenerateIn, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id, request, "report.create")
    try:
        service.regenerate(db, r, actor(request), body.confirm)
    except ReportError as exc:
        raise _err(exc) from exc
    return _out(db, [r], user=current_user(request))[0]


@router.post("/{report_id}/finalize", response_model=ReportOut)
@access.policy("report.finalize")
def finalize(report_id: Id, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id, request, "report.finalize")
    try:
        service.finalize(db, r)
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_FINALIZE", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": r.current_version})
    return _out(db, [r], user=current_user(request))[0]


@router.post("/{report_id}/reopen", response_model=ReportOut)
@access.policy("report.finalize")
def reopen(report_id: Id, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id, request, "report.finalize")
    try:
        service.reopen(db, r)
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_REOPEN", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": r.current_version})
    return _out(db, [r], user=current_user(request))[0]


@router.get("/{report_id}/export")
@access.policy("project.view")
def export_file(report_id: Id, db: DB, request: Request, format: Literal["docx", "pdf"] = "docx",  # noqa: A002
                version: Annotated[int | None, Query(ge=1)] = None) -> Response:
    r = _load(db, report_id, request)
    v = service.version(db, r, version)
    if v is None:
        raise HTTPException(409 if version is None else 404, "내보낼 보고서 버전이 없습니다.")
    data = export.to_docx(r, v, templates.docx_file(templates.template_of(db, r))) if format == "docx" else export.to_pdf(r, v)
    name = export.filename(r, v, format)
    audit_request(db, request, "REPORT_EXPORT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version, "format": format})
    return Response(data, media_type=MIME[format], headers={"Content-Disposition": f"attachment; filename=\"report.{format}\"; filename*=UTF-8''{quote(name)}",
                                                            "X-Content-Type-Options": "nosniff"})


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("report.finalize")
def delete(report_id: Id, db: DB, request: Request) -> Response:
    r = _load(db, report_id, request, "report.finalize")
    detail_ = {"title": r.title, "kind": r.kind, "versions": r.current_version, "status": r.status}
    pid = r.project_id
    db.delete(r)
    db.commit()
    audit_request(db, request, "DELETE", target_type="report", target_id=report_id, project_id=pid, detail=detail_)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
