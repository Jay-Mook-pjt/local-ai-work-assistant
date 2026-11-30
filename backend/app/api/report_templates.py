"""SI-J API: report templates (sections + optional DOCX form).

Common templates (no project) are managed by an ADMIN; a project's own templates by its PM·PL (report.template).
Anyone who can see the project can list and use them. Templates are switched off, never deleted."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.services.report import ReportError, templates

router = APIRouter(prefix="/api/report-templates", tags=["reports"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Kind = Literal["WEEKLY", "MONTHLY", "PROJECT", "MEETING", "TECH", "ISSUE", "TASK_RESULT", "CHANGE", "TEST", "DELIVERABLE", "COMPLETION"]
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _err(exc: ReportError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


class SectionIn(BaseModel):
    key: str = Field(max_length=40)
    title: str = Field(max_length=100)
    guide: str | None = Field(default=None, max_length=300)


class TemplateIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=200)
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    sections: list[SectionIn] = Field(min_length=1, max_length=15)


class TemplatePatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    sections: list[SectionIn] | None = Field(default=None, min_length=1, max_length=15)
    active: bool | None = None


def _manage(db, request: Request, project_id: str | None) -> None:
    """ADMIN for a common template, report.template in the project for a project template."""
    if project_id:
        access.require(db, request, "report.template", project_id)
    elif not access.is_admin(current_user(request)):
        raise HTTPException(403, "공통 템플릿은 관리자만 관리할 수 있습니다. 프로젝트 템플릿으로 만드세요.")


def _load(db, request: Request, tid: str, manage: bool = False):
    try:
        t = templates.get(db, tid)
    except ReportError as exc:
        raise _err(exc) from exc
    if t.project_id:
        access.require(db, request, "project.view", t.project_id)
    if manage:
        _manage(db, request, t.project_id)
    return t


@router.get("")
@access.policy("login")
def list_templates(db: DB, request: Request, kind: Kind | None = None, project_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
                   include_inactive: bool = False) -> list[dict]:
    if project_id:
        access.require(db, request, "project.view", project_id)
    return templates.list_for(db, kind=kind, project_id=project_id, include_inactive=include_inactive)


@router.post("", status_code=201)
@access.policy("report.template")
def create_template(body: TemplateIn, db: DB, request: Request) -> dict:
    _manage(db, request, body.project_id)
    try:
        t = templates.create(db, kind=body.kind, name=body.name, project_id=body.project_id, sections=[s.model_dump() for s in body.sections], by=actor(request))
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_TEMPLATE_CREATE", target_type="report_template", target_id=t.id, project_id=t.project_id,
                  detail={"kind": t.kind, "name": t.name, "sections": len(t.sections)})
    return templates.out(t)


@router.get("/{tid}")
@access.policy("project.view")
def get_template(tid: Hex, db: DB, request: Request) -> dict:
    t = _load(db, request, tid)
    u = current_user(request)
    can_manage = access.can(db, u, "report.template", t.project_id) if t.project_id else access.is_admin(u)
    return templates.out(t) | {"can": {"manage": can_manage}}


@router.patch("/{tid}")
@access.policy("report.template")
def patch_template(tid: Hex, body: TemplatePatch, db: DB, request: Request) -> dict:
    t = _load(db, request, tid, manage=True)
    try:
        templates.update(db, t, name=body.name, sections=[s.model_dump() for s in body.sections] if body.sections is not None else None, active=body.active)
    except ReportError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "REPORT_TEMPLATE_UPDATE", target_type="report_template", target_id=t.id, project_id=t.project_id,
                  detail={"fields": sorted(body.model_dump(exclude_unset=True))})
    return templates.out(t)


@router.post("/{tid}/docx")
@access.policy("report.template")
def upload_form(tid: Hex, db: DB, request: Request, file: UploadFile = File(...)) -> dict:
    t = _load(db, request, tid, manage=True)
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > templates.MAX_DOCX_BYTES + 1024 * 1024:
        raise HTTPException(413, "양식 파일은 5MB까지 올릴 수 있습니다.")
    try:
        templates.save_docx(db, t, file.file, file.filename)
    except ReportError as exc:
        raise _err(exc) from exc
    finally:
        file.file.close()
    audit_request(db, request, "REPORT_TEMPLATE_FORM", target_type="report_template", target_id=t.id, project_id=t.project_id,
                  detail={"filename": t.docx_filename, "sha256": t.docx_sha256, "size": t.docx_size})
    return templates.out(t)


@router.delete("/{tid}/docx")
@access.policy("report.template")
def clear_form(tid: Hex, db: DB, request: Request) -> dict:
    t = _load(db, request, tid, manage=True)
    templates.clear_docx(db, t)
    audit_request(db, request, "REPORT_TEMPLATE_FORM", target_type="report_template", target_id=t.id, project_id=t.project_id, detail={"cleared": True})
    return templates.out(t)


@router.get("/{tid}/docx")
@access.policy("project.view")
def download_form(tid: Hex, db: DB, request: Request) -> Response:
    t = _load(db, request, tid)
    p = templates.docx_file(t)
    if p is None:
        raise HTTPException(404, "양식 파일이 없습니다.")
    name = t.docx_filename or "form.docx"
    return Response(p.read_bytes(), media_type=DOCX, headers={"Content-Disposition": f"attachment; filename=\"form.docx\"; filename*=UTF-8''{quote(name)}",
                                                                "X-Content-Type-Options": "nosniff"})
