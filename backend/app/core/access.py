"""Roles and project-level permissions (SI-C, design docs/SI-B-design.md §3).

Two levels:
* system role  users.role            ADMIN | PM | PL | MEMBER (NULL = MEMBER). ADMIN may do everything;
                                     PM/ADMIN may create projects. Nothing else is decided by it.
* project role project_members.role  PM | PL | MEMBER | TESTER — decides what a user may do IN a project.

A project the user is not a member of is invisible: it answers 404, exactly like a missing one, so
its existence is not revealed. A visible project with too low a role answers 403.

`project_path_guard` runs for EVERY route (app-level dependency): any route whose path has a
`{project_id}` needs at least `project.view` there. Finer checks call `check()` in the route.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Project, ProjectMember, User

SYSTEM_ROLES = ("ADMIN", "PM", "PL", "MEMBER")
PROJECT_ROLES = ("PM", "PL", "MEMBER", "TESTER")
ROLE_LABEL = {"ADMIN": "관리자", "PM": "PM", "PL": "PL", "MEMBER": "구성원", "TESTER": "테스트 담당"}

_ALL = frozenset(PROJECT_ROLES)
_PM = frozenset({"PM"})
_PM_PL = frozenset({"PM", "PL"})
_TEST = frozenset({"PM", "PL", "TESTER"})

# permission → project roles that have it (ADMIN has all). Later phases add their own entries.
PERMISSIONS: dict[str, frozenset[str]] = {
    "project.view": _ALL,
    "project.edit": _PM,  # basic information, scope, phases
    "project.members": _PM,
    "project.close": _PM,
    "project.delete": _PM,
    "link.create": _ALL,
    "link.delete": _PM_PL,  # also the link's own creator, see trace.delete_link
    "link.decide": _PM_PL,  # confirm / reject an AI or rule proposal
    "wbs.edit": _PM_PL,  # structure, dates, assignees, dependencies, meeting-task links
    "wbs.progress": _ALL,  # progress / status / actual dates — only on items assigned to the user (see api.si_wbs)
    "wbs.baseline": _PM,  # set the first baseline, approve baseline changes
    "req.edit": _PM_PL,  # create / edit requirements, move them through their states
    "req.approve": _PM_PL,  # approve or reject (user decision 2026-11-26: PM and PL)
    "req.rollback": _PM,  # take an implemented / verified requirement back
    "cr.create": _ALL,  # anyone in the project may raise a change request
    "cr.edit": _PM_PL,
    "cr.impact": _PM_PL,  # run the impact analysis, confirm / dismiss impacts
    "cr.approve": _PM,
    "deliv.edit": _PM_PL,  # register / edit / delete deliverables, record the submission
    "deliv.upload": _ALL,  # add a file version
    "deliv.approve": _PM,  # besides the deliverable's named approver
    "test.manage": _TEST,  # test cases, test runs (plans)
    "test.record": _ALL,  # record a result, register a defect
    "defect.manage": _TEST,  # triage, verify, close, reopen defects (the assignee works on their own)
    "report.template": _PM_PL,  # the project's own report templates (common templates: ADMIN)
}
PERMISSION_LABEL = {
    "project.view": "프로젝트 조회",
    "project.edit": "프로젝트 정보·단계 수정",
    "project.members": "프로젝트 구성원 관리",
    "project.close": "프로젝트 종료·재개",
    "project.delete": "프로젝트 삭제",
    "link.create": "연결 만들기",
    "link.delete": "연결 삭제",
    "link.decide": "제안된 연결 확정·거절",
    "wbs.edit": "WBS·일정 편집",
    "wbs.progress": "담당 작업 진행률 갱신",
    "wbs.baseline": "기준 일정 확정·변경 승인",
    "req.edit": "요구사항 등록·수정",
    "req.approve": "요구사항 승인·기각",
    "req.rollback": "구현·검증된 요구사항 되돌리기",
    "cr.create": "변경 요청 등록",
    "cr.edit": "변경 요청 관리",
    "cr.impact": "변경 영향 분석·확정",
    "cr.approve": "변경 요청 승인·기각",
    "deliv.edit": "산출물 등록·관리",
    "deliv.upload": "산출물 파일 올리기",
    "deliv.approve": "산출물 승인 (지정 승인자 외)",
    "test.manage": "테스트 케이스·차수 관리",
    "test.record": "테스트 결과·결함 등록",
    "defect.manage": "결함 분류·확인·종료",
    "report.template": "프로젝트 보고서 템플릿 관리",
}


class AccessDenied(Exception):
    def __init__(self, message: str, status_code: int = 403):
        super().__init__(message)
        self.status_code = status_code


def system_role(user: User | None) -> str:
    return (user.role or "MEMBER") if user is not None else "ANONYMOUS"


def is_admin(user: User | None) -> bool:
    return user is not None and user.role == "ADMIN"


def can_create_project(user: User | None) -> bool:
    return system_role(user) in ("ADMIN", "PM")


def project_role(db: Session, user: User | None, project_id: str) -> str | None:
    """The user's active role in the project (None = not a member)."""
    if user is None:
        return None
    return db.scalar(select(ProjectMember.project_role).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user.id,
                                                             ProjectMember.left_at.is_(None)))


def can(db: Session, user: User | None, perm: str, project_id: str) -> bool:
    if perm not in PERMISSIONS:
        raise KeyError(f"unknown permission: {perm}")  # a typo must fail loudly, never grant
    if user is None:
        return False
    if is_admin(user):
        return True
    role = project_role(db, user, project_id)
    return role is not None and role in PERMISSIONS[perm]


def permissions(db: Session, user: User | None, project_id: str) -> list[str]:
    return [p for p in PERMISSIONS if can(db, user, p, project_id)]


def check(db: Session, user: User | None, perm: str, project_id: str) -> None:
    """Raises AccessDenied: 404 when the project is not visible to the user, 403 when the role is too low."""
    if can(db, user, perm, project_id):
        return
    if perm != "project.view" and can(db, user, "project.view", project_id):
        raise AccessDenied(f"이 작업 권한이 없습니다 ({PERMISSION_LABEL.get(perm, perm)}).", 403)
    raise AccessDenied("프로젝트를 찾을 수 없습니다.", 404)


def visible_project_ids(db: Session, user: User | None) -> set[str] | None:
    """None = every project (ADMIN). Otherwise the ids of the projects the user is an active member of."""
    if is_admin(user):
        return None
    if user is None:
        return set()
    return set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id, ProjectMember.left_at.is_(None))))


def filter_visible(db: Session, user: User | None, project_ids: list[str] | set[str]) -> list[str]:
    vis = visible_project_ids(db, user)
    return [p for p in project_ids if vis is None or p in vis]


def _deny(db: Session, request: Request, exc: AccessDenied, perm: str, project_id: str | None) -> HTTPException:
    from app.core.security import audit_request  # noqa: PLC0415

    audit_request(db, request, "ACCESS_DENIED", target_type="project", target_id=project_id, project_id=project_id,
                  detail={"permission": perm, "path": request.url.path, "method": request.method, "status": exc.status_code})
    return HTTPException(exc.status_code, str(exc))


def require(db: Session, request: Request, perm: str, project_id: str) -> None:
    """For use inside a route: checks the current user and records a denial in the audit log."""
    from app.core.security import current_user  # noqa: PLC0415

    try:
        check(db, current_user(request), perm, project_id)
    except AccessDenied as exc:
        raise _deny(db, request, exc, perm, project_id) from exc


def project_path_guard(request: Request, db: Session = Depends(get_db)) -> None:  # noqa: B008
    """App-level dependency: `project.view` on every route with a {project_id} in its path.
    An unknown id is left to the route (its own 404/422)."""
    pid: Any = request.path_params.get("project_id")
    if not isinstance(pid, str) or request.scope.get("type") != "http":
        return
    from app.core.security import current_user  # noqa: PLC0415

    user = current_user(request)
    if user is None:  # the auth middleware already answered 401 for non-public paths
        return
    if is_admin(user) or db.get(Project, pid) is None:
        return
    try:
        check(db, user, "project.view", pid)
    except AccessDenied as exc:
        raise _deny(db, request, exc, "project.view", pid) from exc
