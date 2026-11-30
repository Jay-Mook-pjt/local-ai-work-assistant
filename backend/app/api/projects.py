"""Project management API (PHASE 8-1)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, status

from app.api.deps import DB
from app.core import access
from app.core.security import audit_request, current_user
from app.schemas.meeting import MeetingOut
from app.schemas.project import (
    HistoryContextOut,
    HistorySearchIn,
    ProjectActionItemOut,
    ProjectDecisionsOut,
    ProjectDeletePreview,
    ProjectDeleteResult,
    ProjectExportOut,
    ProjectIn,
    ProjectIssuesOut,
    ProjectMemoryOut,
    ProjectOut,
    ProjectStatus,
)
from app.services import project_service

router = APIRouter(prefix="/api/projects", tags=["projects"])
ProjectId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _err(exc: project_service.ProjectError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


@router.get("", response_model=list[ProjectOut])
@access.policy("login")
def list_projects(
    db: DB,
    request: Request,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status_: Annotated[ProjectStatus | None, Query(alias="status")] = None,
    include_archived: bool = False,
) -> list[ProjectOut]:
    return project_service.list_projects(db, q=q, status=status_, include_archived=include_archived,
                                         visible=access.visible_project_ids(db, current_user(request)))


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
@access.policy("login")
def create_project(body: ProjectIn, db: DB, request: Request) -> ProjectOut:
    user = current_user(request)
    if not access.can_create_project(user):
        raise HTTPException(403, "프로젝트를 만들 권한이 없습니다 (관리자·PM만 가능).")
    try:
        p = project_service.create(db, body)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc
    from app.services.si import project_org  # noqa: PLC0415

    project_org.add_creator(db, p.id, user)  # SI-C: the creator is the project's PM
    return project_service.to_out(db, p)


@router.get("/{project_id}", response_model=ProjectOut)
@access.policy("project.view")
def get_project(project_id: ProjectId, db: DB) -> ProjectOut:
    try:
        return project_service.to_out(db, project_service.get(db, project_id))
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.put("/{project_id}", response_model=ProjectOut)
@access.policy("project.edit")
def update_project(project_id: ProjectId, body: ProjectIn, db: DB, request: Request) -> ProjectOut:
    """Full update. Archiving = status ARCHIVED (keeps everything, hidden from the default list)."""
    access.require(db, request, "project.edit", project_id)
    try:
        p = project_service.update_project(db, project_id, body)
        audit_request(db, request, "PROJECT_UPDATE", target_type="project", target_id=project_id, project_id=project_id, detail={"status": p.status, "name": p.name})
        return project_service.to_out(db, p)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.get("/{project_id}/delete-preview", response_model=ProjectDeletePreview)
@access.policy("project.delete")
def delete_preview(project_id: ProjectId, db: DB, request: Request) -> ProjectDeletePreview:
    access.require(db, request, "project.delete", project_id)
    try:
        return project_service.delete_preview(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.delete("/{project_id}", response_model=ProjectDeleteResult)
@access.policy("project.delete")
def delete_project(project_id: ProjectId, db: DB, request: Request, confirm_code: Annotated[str | None, Query(max_length=50)] = None) -> ProjectDeleteResult:
    """Requires ?confirm_code=<project_code>. Meetings and minutes are kept and only unlinked."""
    access.require(db, request, "project.delete", project_id)
    try:
        n = project_service.delete(db, project_id, confirm_code)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DELETE", target_type="project", target_id=project_id, detail={"project_code": confirm_code, "meetings_unlinked": n})
    return ProjectDeleteResult(deleted=True, meetings_unlinked=n)


# ---- Detail tabs (read-only; scoped to meetings.project_id) ---------------------------


@router.get("/{project_id}/meetings", response_model=list[MeetingOut])
@access.policy("project.view")
def project_meetings(project_id: ProjectId, db: DB) -> list[MeetingOut]:
    try:
        return [MeetingOut.model_validate(m) for m in project_service.meetings(db, project_id)]
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.get("/{project_id}/action-items", response_model=list[ProjectActionItemOut])
@access.policy("project.view")
def project_action_items(project_id: ProjectId, db: DB) -> list[ProjectActionItemOut]:
    try:
        return project_service.action_items(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.get("/{project_id}/decisions", response_model=ProjectDecisionsOut)
@access.policy("project.view")
def project_decisions(project_id: ProjectId, db: DB) -> ProjectDecisionsOut:
    try:
        return project_service.decisions(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.get("/{project_id}/issues", response_model=ProjectIssuesOut)
@access.policy("project.view")
def project_issues(project_id: ProjectId, db: DB) -> ProjectIssuesOut:
    try:
        return project_service.issues(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


@router.get("/{project_id}/memory", response_model=list[ProjectMemoryOut])
@access.policy("project.view")
def project_memory(project_id: ProjectId, db: DB) -> list[ProjectMemoryOut]:
    try:
        return project_service.memories_out(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc


# ---- Past-meeting search (PHASE 8-4) -----------------------------------------------------


@router.post("/{project_id}/history-search", response_model=HistoryContextOut)
@access.policy("project.view")
def history_search(project_id: ProjectId, body: HistorySearchIn, db: DB) -> HistoryContextOut:
    """Earlier meetings of THIS project relevant to a new meeting (agenda first, then open work,
    related decisions, recency). Read-only; nothing outside the project is searched."""
    try:
        return project_service.history_context(db, project_id, body)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc



@router.get("/{project_id}/exports", response_model=list[ProjectExportOut])
@access.policy("project.view")
def project_exports(project_id: ProjectId, db: DB) -> list[ProjectExportOut]:
    """Generated minutes DOCX of this project's meetings (uploaded work documents arrive in PHASE F)."""
    try:
        return project_service.exports(db, project_id)
    except project_service.ProjectError as exc:
        raise _err(exc) from exc
