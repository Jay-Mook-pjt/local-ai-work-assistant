"""Roles and project-level permissions (SI-C, design docs/SI-B-design.md §3).

Two levels:
* system role  users.role            ADMIN | PM | PL | MEMBER (NULL = MEMBER). ADMIN may do everything;
                                     PM/ADMIN may create projects. Nothing else is decided by it.
* project role project_members.role  PM | PL | DEVELOPER | MEMBER | TESTER — decides what a user may do IN a project.
                                     (DEVELOPER: role-based workspace PHASE 1, same rights as MEMBER; its own workspace)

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
PROJECT_ROLES = ("PM", "PL", "DEVELOPER", "MEMBER", "TESTER")
ROLE_LABEL = {"ADMIN": "관리자", "PM": "PM", "PL": "PL", "DEVELOPER": "개발자", "MEMBER": "구성원", "TESTER": "테스트 담당"}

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
    # SI-K: the features from before SI-B (meetings, tasks, documents, reports, mail, AI views)
    "meeting.create": _ALL,  # register a meeting in the project, or move one into it
    "meeting.edit": _ALL,  # audio, analysis, minutes, speakers, meeting tasks, DOCX
    "meeting.delete": _PM_PL,  # also the meeting's registrant
    "memory.decide": _PM_PL,  # accept / revoke what a meeting adds to the project records
    "task.edit": _PM_PL,  # also the task's own assignee
    "doc.upload": _ALL,  # work documents: upload, rename, re-index
    "doc.delete": _PM_PL,  # also the uploader
    "report.create": _PM_PL,  # create, edit, regenerate, restore a version
    "report.finalize": _PM,  # finalize, reopen, delete
    "mail.send": _ALL,  # minutes / report / project-status mail (preview, then the user sends; user decision 2026-11-30)
    "contact.manage": _PM_PL,  # the project's contacts
    "intel.manage": _PM_PL,  # rescans, rebuilds, risk-signal status, decision certainty, AI summaries, semantic index
    "briefing.create": _ALL,  # meeting briefings (delete: PM·PL or the briefing's creator)
    "workflow.run": _PM_PL,  # start a workflow and decide its steps
    # Role-based workspace PHASE 1 (docs/role-workspace/PHASE0-analysis.md §6.3, user decision D3 2026-12-01)
    "ai.context": _ALL,  # the project's records may be used by AI answers / analyses for this user (see ai_project_ids)
    "techenv.edit": _PM_PL,  # the project's technical environment (language, framework, DB, conventions …)
    "knowledge.verify": _PM_PL,  # confirm a solved case as verified knowledge (never the AI, never the author alone)
    "worklog.write": _ALL,  # comments and work records on a work item
    "myreport.create": _ALL,  # one's own daily / weekly work report (project reports stay report.create)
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
    "meeting.create": "회의 등록",
    "meeting.edit": "회의록·음성·회의 업무 편집",
    "meeting.delete": "회의 삭제",
    "memory.decide": "회의 기록을 프로젝트 기록으로 확정",
    "task.edit": "업무 수정",
    "doc.upload": "업무 문서 올리기·수정",
    "doc.delete": "업무 문서 삭제",
    "report.create": "보고서 작성·수정",
    "report.finalize": "보고서 확정·삭제",
    "mail.send": "메일 작성·발송",
    "contact.manage": "연락처 관리",
    "intel.manage": "프로젝트 분석 다시 실행·상태 지정",
    "briefing.create": "회의 브리핑 만들기",
    "workflow.run": "워크플로 실행·단계 승인",
    "ai.context": "AI 답변·분석에 프로젝트 자료 사용",
    "techenv.edit": "기술 환경 편집",
    "knowledge.verify": "검증된 기술 지식 확정",
    "worklog.write": "업무 댓글·수행 기록",
    "myreport.create": "개인 업무보고 작성",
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
    if role is None or role not in PERMISSIONS[perm]:
        return False
    if perm == "req.approve" and role == "PL" and not approval_policy(db)["pl_can_approve_requirements"]:
        return False  # SI-K: the approval policy can leave requirement approval to the PM
    return True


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


def ai_project_ids(db: Session, user: User | None) -> set[str] | None:
    """The projects whose records AI answers / analyses may use for this user: visible AND `ai.context`.
    None = every project (ADMIN). Never wider than visible_project_ids."""
    if is_admin(user):
        return None
    if user is None:
        return set()
    return set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id, ProjectMember.left_at.is_(None),
                                                                ProjectMember.project_role.in_(sorted(PERMISSIONS["ai.context"])))))


# Role-based workspace: which workspace a project role opens, and which wins when a user has several (PM first).
WORKSPACE_OF = {"PM": "PM", "PL": "PL", "TESTER": "QA", "DEVELOPER": "DEV", "MEMBER": "MEMBER"}
WORKSPACE_ORDER = ("PM", "PL", "QA", "DEV", "MEMBER")


def primary_workspace(user: User | None, roles: list[str]) -> str:
    """The workspace shown when no project is chosen: the one of the role the user holds most often among their active
    projects (ties: WORKSPACE_ORDER). Without any project: ADMIN / system PM → PM, system PL → PL, else MEMBER."""
    spaces = [WORKSPACE_OF[r] for r in roles if r in WORKSPACE_OF]
    if spaces:
        return min(set(spaces), key=lambda w: (-spaces.count(w), WORKSPACE_ORDER.index(w)))
    sr = system_role(user)
    return "PM" if sr in ("ADMIN", "PM") else "PL" if sr == "PL" else "MEMBER"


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


# ---- SI-K: approval policy ------------------------------------------------------------------------

POLICY_KEY = "approval_policy"
POLICY_DEFAULT = {"pl_can_approve_requirements": True, "no_self_approval": False}
POLICY_LABEL = {"pl_can_approve_requirements": "PL도 요구사항을 승인할 수 있음",
                "no_self_approval": "요청한 사람은 자기 요청을 승인할 수 없음"}


def approval_policy(db: Session) -> dict[str, bool]:
    """Admin-set rules on top of the permission table (app_settings, JSON). Unknown / broken values fall back to the default."""
    import json  # noqa: PLC0415

    from app.models import AppSetting  # noqa: PLC0415

    row = db.get(AppSetting, POLICY_KEY)
    out = dict(POLICY_DEFAULT)
    if row is not None:
        try:
            saved = json.loads(row.value)
        except ValueError:
            saved = {}
        if isinstance(saved, dict):
            out |= {k: v for k, v in saved.items() if k in POLICY_DEFAULT and isinstance(v, bool)}
    return out


# ---- SI-K: every route declares who may call it ------------------------------------------------------

PUBLIC, LOGIN, ADMIN = "public", "login", "admin"


def policy(rule: str):
    """Route declaration, placed right above the `def`:
    * "public"  no login (health, login …)
    * "login"   any logged-in user; the route itself shows only what the user may see (own data, filtered lists)
    * "admin"   system ADMIN only (enforced by the app-level guard)
    * a permission from PERMISSIONS: needed in the project the route acts on. When the path has {project_id}
      the guard enforces it; otherwise the route finds the object's project and checks it (require_on).
    A route without a declaration is refused (fail closed); tests/test_si_k_routes.py checks every route."""
    if rule not in (PUBLIC, LOGIN, ADMIN) and rule not in PERMISSIONS:
        raise KeyError(f"unknown route policy: {rule}")

    def mark(fn):
        fn.__access__ = rule
        return fn

    return mark


def route_policy(endpoint: Any) -> str | None:
    return getattr(endpoint, "__access__", None)


# ---- SI-K: objects outside a project path (meetings, tasks, documents, reports …) -------------------


def owns(user: User | None, owner: str | None) -> bool:
    return user is not None and bool(owner) and owner == user.username


def can_on(db: Session, user: User | None, perm: str, project_id: str | None, owner: str | None = None, *, owner_too: bool = False) -> bool:
    """An object in a project: the permission there (owner_too: or its owner, who must still see the project).
    An object without a project: its owner (registrant) and ADMIN only."""
    if is_admin(user):
        return True
    if not project_id:
        return owns(user, owner)
    if can(db, user, perm, project_id):
        return True
    return owner_too and owns(user, owner) and can(db, user, "project.view", project_id)


def require_on(db: Session, request: Request, perm: str, project_id: str | None, owner: str | None = None, *, owner_too: bool = False,
               not_found: str = "대상을 찾을 수 없습니다.", target: tuple[str, str] | None = None) -> None:
    """404 (with the object's own 'not found' text) when the user may not see it, 403 when visible but not allowed."""
    from app.core.security import audit_request, current_user  # noqa: PLC0415

    user = current_user(request)
    if can_on(db, user, perm, project_id, owner, owner_too=owner_too):
        return
    visible = can_on(db, user, "project.view", project_id, owner)
    status, msg = (403, f"이 작업 권한이 없습니다 ({PERMISSION_LABEL.get(perm, perm)}).") if visible else (404, not_found)
    audit_request(db, request, "ACCESS_DENIED", target_type=target[0] if target else "project", target_id=target[1] if target else project_id,
                  project_id=project_id, detail={"permission": perm, "path": request.url.path, "method": request.method, "status": status})
    raise HTTPException(status, msg)


class Visible:
    """What one user may see, for list / dashboard / AI queries. `all` = ADMIN (no filter)."""

    def __init__(self, db: Session, user: User | None):
        self.user = user
        self.username = user.username if user is not None else None
        self.projects = visible_project_ids(db, user)  # None = every project
        self.all = self.projects is None

    def project_ok(self, project_id: str | None, owner: str | None = None) -> bool:
        if self.all:
            return True
        return (project_id in self.projects) if project_id else (owner is not None and owner == self.username)

    def projects_clause(self, col):
        """Rows of visible projects only (rows without a project are not included)."""
        return None if self.all else col.in_(sorted(self.projects))

    def owned_clause(self, project_col, owner_col):
        """Rows of visible projects, plus the user's own rows that have no project."""
        from sqlalchemy import and_, or_  # noqa: PLC0415

        if self.all:
            return None
        return or_(project_col.in_(sorted(self.projects)), and_(project_col.is_(None), owner_col.is_not(None), owner_col == self.username))

    def meeting_clause(self, M=None):
        from sqlalchemy import and_, or_  # noqa: PLC0415

        from app.models import Meeting  # noqa: PLC0415

        M = M or Meeting
        if self.all:
            return None
        return or_(M.project_id.in_(sorted(self.projects)), and_(M.project_id.is_(None), M.created_by.is_not(None), M.created_by == self.username))

    def own_meetings(self):
        """Subquery: ids of the user's meetings that have no project."""
        from app.models import Meeting  # noqa: PLC0415

        return select(Meeting.id).where(Meeting.project_id.is_(None), Meeting.created_by.is_not(None), Meeting.created_by == self.username)

    def task_clause(self, A=None):
        """A task follows its meeting (as every task list does: tasks are listed with their meeting's project)."""
        from app.models import ActionItem, Meeting  # noqa: PLC0415

        A = A or ActionItem
        if self.all:
            return None
        return A.meeting_id.in_(select(Meeting.id).where(self.meeting_clause()))


def where(stmt, clause):
    return stmt if clause is None else stmt.where(clause)


def project_path_guard(request: Request, db: Session = Depends(get_db)) -> None:  # noqa: B008
    """App-level dependency for EVERY route (SI-C, SI-K):
    * the route must carry a policy() declaration — none = refused (fail closed);
    * "admin" routes: system ADMIN only;
    * a {project_id} in the path: the declared permission there (at least project.view; an unknown id is left to the route)."""
    if request.scope.get("type") != "http":
        return
    from app.core.security import audit_request, current_user  # noqa: PLC0415

    rule = route_policy(request.scope.get("endpoint"))
    user = current_user(request)
    if rule is None:
        raise HTTPException(403, "권한이 선언되지 않은 경로입니다.")
    if rule == PUBLIC or user is None:  # user None: the auth middleware already answered 401 for non-public paths
        return
    if rule == ADMIN:
        if not is_admin(user):
            audit_request(db, request, "ACCESS_DENIED", target_type="admin", detail={"permission": ADMIN, "path": request.url.path, "method": request.method, "status": 403})
            raise HTTPException(403, "관리자만 사용할 수 있는 기능입니다.")
        return
    pid: Any = request.path_params.get("project_id")
    if not isinstance(pid, str) or is_admin(user) or db.get(Project, pid) is None:
        return
    perm = rule if rule in PERMISSIONS else "project.view"
    try:
        check(db, user, perm, pid)
    except AccessDenied as exc:
        raise _deny(db, request, exc, perm, pid) from exc
