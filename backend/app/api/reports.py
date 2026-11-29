"""Reports API (PHASE H): AI drafts from the user's records, versioned edits, DOCX/PDF export."""

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request
from app.models import Project, Report, ReportTemplate
from app.schemas.report import RegenerateIn, ReportCreate, ReportDetail, ReportEdit, ReportOut, VersionOut, VersionSummary
from app.services.report import ReportError, export, service, templates
from app.services.report.kinds import KINDS

router = APIRouter(prefix="/api/reports", tags=["reports"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf": "application/pdf"}


def _err(exc: ReportError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _out(db: DB, reports: list[Report], model=ReportOut) -> list:
    pids = {r.project_id for r in reports if r.project_id}
    names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    tids = {r.template_id for r in reports if r.template_id}
    tnames = dict(db.execute(select(ReportTemplate.id, ReportTemplate.name).where(ReportTemplate.id.in_(tids))).all()) if tids else {}
    out = []
    for r in reports:
        o = model.model_validate(r)
        o.kind_label = KINDS[r.kind].label
        o.project_name = names.get(r.project_id)
        o.template_name = tnames.get(r.template_id or "")
        out.append(o)
    return out


def _load(db: DB, report_id: str) -> Report:
    try:
        return service.get(db, report_id)
    except ReportError as exc:
        raise _err(exc) from exc


def _detail(db: DB, r: Report, n: int | None = None) -> ReportDetail:
    out = _out(db, [r], ReportDetail)[0]
    v = service.version(db, r, n)
    out.version = VersionOut.model_validate(v) if v else None
    return out


@router.get("/kinds")
def kinds() -> list[dict]:
    return [{"kind": k, "label": v.label, "scope": v.scope, "needs_topic": v.needs_topic, "sections": [t for _, t in v.sections], "si": v.si,
             "section_keys": [{"key": key, "title": t} for key, t in v.sections]} for k, v in KINDS.items()]


@router.post("", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED)
def create(body: ReportCreate, db: DB, request: Request) -> ReportOut:
    """Creates the report and queues its AI draft; poll GET /api/reports/{id} until generation is READY."""
    if KINDS[body.kind].si and body.project_id:  # SI-J: SI records are read only within the user's projects
        access.require(db, request, "project.view", body.project_id)
    if body.template_id and body.project_id:
        access.require(db, request, "project.view", body.project_id)
    try:
        r = service.create(db, by=actor(request), **body.model_dump())
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_CREATE", target_type="report", target_id=r.id, project_id=r.project_id, detail={"kind": r.kind, "title": r.title})
    return _out(db, [r])[0]


@router.get("", response_model=list[ReportOut])
def listing(db: DB, project: Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")] = None,
            kind: Annotated[str | None, Query(pattern=r"^(WEEKLY|MONTHLY|PROJECT|MEETING|TECH|ISSUE|TASK_RESULT|CHANGE|TEST|DELIVERABLE|COMPLETION)$")] = None,
            status_: Annotated[str | None, Query(alias="status", pattern=r"^(DRAFT|FINAL)$")] = None) -> list[ReportOut]:
    return _out(db, service.listing(db, project=project, kind=kind, status=status_))


@router.get("/{report_id}", response_model=ReportDetail)
def detail(report_id: Id, db: DB) -> ReportDetail:
    return _detail(db, _load(db, report_id))


@router.get("/{report_id}/versions", response_model=list[VersionSummary])
def versions(report_id: Id, db: DB) -> list[VersionSummary]:
    return [VersionSummary.model_validate(v) for v in service.versions(db, _load(db, report_id))]


@router.get("/{report_id}/versions/{n}", response_model=ReportDetail)
def version_detail(report_id: Id, n: Annotated[int, Path(ge=1)], db: DB) -> ReportDetail:
    r = _load(db, report_id)
    out = _detail(db, r, n)
    if out.version is None:
        raise HTTPException(404, "해당 버전을 찾을 수 없습니다.")
    return out


@router.put("/{report_id}", response_model=ReportDetail)
def edit(report_id: Id, body: ReportEdit, db: DB, request: Request) -> ReportDetail:
    """A user edit is saved as a new version (the AI draft and earlier edits stay in the history)."""
    r = _load(db, report_id)
    try:
        v = service.edit(db, r, sections=[s.model_dump() for s in body.sections], title=body.title, note=body.note, base_version=body.base_version,
                         by=actor(request))
    except ReportError as exc:
        db.rollback()
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_EDIT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version})
    return _detail(db, r)


@router.post("/{report_id}/versions/{n}/restore", response_model=ReportDetail)
def restore(report_id: Id, n: Annotated[int, Path(ge=1)], db: DB, request: Request) -> ReportDetail:
    r = _load(db, report_id)
    try:
        v = service.restore(db, r, n, actor(request))
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_EDIT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version, "restored_from": n})
    return _detail(db, r)


@router.post("/{report_id}/regenerate", response_model=ReportOut, status_code=status.HTTP_202_ACCEPTED)
def regenerate(report_id: Id, body: RegenerateIn, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id)
    try:
        service.regenerate(db, r, actor(request), body.confirm)
    except ReportError as exc:
        raise _err(exc) from exc
    return _out(db, [r])[0]


@router.post("/{report_id}/finalize", response_model=ReportOut)
def finalize(report_id: Id, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id)
    try:
        service.finalize(db, r)
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_FINALIZE", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": r.current_version})
    return _out(db, [r])[0]


@router.post("/{report_id}/reopen", response_model=ReportOut)
def reopen(report_id: Id, db: DB, request: Request) -> ReportOut:
    r = _load(db, report_id)
    try:
        service.reopen(db, r)
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_REOPEN", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": r.current_version})
    return _out(db, [r])[0]


@router.get("/{report_id}/export")
def export_file(report_id: Id, db: DB, request: Request, format: Literal["docx", "pdf"] = "docx",  # noqa: A002
                version: Annotated[int | None, Query(ge=1)] = None) -> Response:
    r = _load(db, report_id)
    v = service.version(db, r, version)
    if v is None:
        raise HTTPException(409 if version is None else 404, "내보낼 보고서 버전이 없습니다.")
    data = export.to_docx(r, v, templates.docx_file(templates.template_of(db, r))) if format == "docx" else export.to_pdf(r, v)
    name = export.filename(r, v, format)
    audit_request(db, request, "REPORT_EXPORT", target_type="report", target_id=r.id, project_id=r.project_id, detail={"version": v.version, "format": format})
    return Response(data, media_type=MIME[format], headers={"Content-Disposition": f"attachment; filename=\"report.{format}\"; filename*=UTF-8''{quote(name)}",
                                                            "X-Content-Type-Options": "nosniff"})


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(report_id: Id, db: DB, request: Request) -> Response:
    r = _load(db, report_id)
    detail_ = {"title": r.title, "kind": r.kind, "versions": r.current_version, "status": r.status}
    pid = r.project_id
    db.delete(r)
    db.commit()
    audit_request(db, request, "DELETE", target_type="report", target_id=report_id, project_id=pid, detail=detail_)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
