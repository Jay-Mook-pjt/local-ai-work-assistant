"""Report lifecycle. Nothing is overwritten: drafts, edits and restores each add a version.

FINAL reports are read-only until the user reopens them. A new AI draft never silently replaces a
user's edit: regenerating over an edited version needs confirm=True (the edit stays in history).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Meeting, Project, Report, ReportVersion, utcnow
from app.services import background_jobs
from app.services.report import ReportError
from app.services.report.generate import JOB_KIND
from app.services.report.kinds import KINDS, default_period

MAX_BODY = 20000


def get(db: Session, report_id: str) -> Report:
    r = db.get(Report, report_id)
    if r is None:
        raise ReportError("보고서를 찾을 수 없습니다.", 404)
    return r


def version(db: Session, r: Report, n: int | None = None) -> ReportVersion | None:
    n = r.current_version if n is None else n
    return db.scalar(select(ReportVersion).where(ReportVersion.report_id == r.id, ReportVersion.version == n)) if n else None


def versions(db: Session, r: Report) -> list[ReportVersion]:
    return list(db.scalars(select(ReportVersion).where(ReportVersion.report_id == r.id).order_by(ReportVersion.version.desc())))


def add_version(db: Session, r: Report, content: dict, sources: list, notes: list | None, origin: str, by: str, *, note: str | None,
                llm_model: str | None = None) -> ReportVersion:
    n = (db.scalar(select(func.max(ReportVersion.version)).where(ReportVersion.report_id == r.id)) or 0) + 1
    v = ReportVersion(report_id=r.id, version=n, content=content, sources=sources, notes=notes or None, origin=origin, created_by=by,
                      note=(note or "").strip()[:1000] or None, llm_model=llm_model)
    db.add(v)
    r.current_version, r.updated_at = n, utcnow()
    db.commit()
    return v


def _enqueue(db: Session, r: Report, by: str) -> None:
    try:
        background_jobs.enqueue(db, JOB_KIND, payload={"report_id": r.id}, project_id=r.project_id, target_type="report", target_id=r.id,
                                dedupe_key=f"report:{r.id}", created_by=by)
    except background_jobs.DuplicateJobError as exc:
        raise ReportError("이 보고서의 초안을 이미 만드는 중입니다.", 409) from exc
    r.generation, r.generation_message = "PENDING", "초안 작성 대기 중"
    db.commit()


def create(db: Session, *, kind: str, by: str, project_id: str | None = None, project_ids: list[str] | None = None, meeting_id: str | None = None,
           topic: str | None = None, assignee: str | None = None, period_start: date | None = None, period_end: date | None = None,
           title: str | None = None, today: date | None = None, template_id: str | None = None) -> Report:
    if kind not in KINDS:
        raise ReportError("알 수 없는 보고서 종류입니다.", 422)
    k = KINDS[kind]
    today = today or date.today()
    if period_start and period_end and period_start > period_end:
        raise ReportError("시작일이 종료일보다 늦습니다.", 422)
    if not period_start and not period_end:
        period_start, period_end = default_period(kind, today)
    names: list[str] = []
    if k.scope == "MEETING":
        m = db.get(Meeting, meeting_id) if meeting_id else None
        if m is None:
            raise ReportError("회의 결과 보고서는 대상 회의를 선택해야 합니다.", 422)
        project_id, project_ids, period_start, period_end = m.project_id, None, m.meeting_date, m.meeting_date
        names = [m.title]
    else:
        for pid in [project_id] if project_id else (project_ids or []):
            p = db.get(Project, pid)
            if p is None:
                raise ReportError("프로젝트를 찾을 수 없습니다.", 404)
            names.append(p.name)
        if k.scope == "SINGLE" and not project_id:
            raise ReportError(f"{k.label}는 프로젝트를 하나 선택해야 합니다.", 422)
        if project_ids and len(project_ids) == 1:
            project_id, project_ids = project_ids[0], None
    if k.needs_topic and not (topic or "").strip():
        raise ReportError("기술 검토 보고서는 검토 주제를 입력해야 합니다.", 422)
    if template_id:  # SI-J
        from app.services.report import templates  # noqa: PLC0415

        templates.check_for_report(db, template_id, kind, project_id)
    if not title:
        scope = names[0] if len(names) == 1 else (f"{names[0]} 외 {len(names) - 1}개" if names else "전체 프로젝트")
        when = f" ({period_start} ~ {period_end})" if period_start and k.scope != "MEETING" else ""
        title = f"{k.label} — {scope}{when}" + (f" — {topic.strip()}" if topic and topic.strip() else "")
    r = Report(kind=kind, title=title.strip()[:300], project_id=project_id, project_ids=project_ids or None, meeting_id=meeting_id if k.scope == "MEETING" else None,
               topic=(topic or "").strip()[:300] or None, assignee=(assignee or "").strip()[:200] or None, period_start=period_start, period_end=period_end,
               created_by=by, template_id=template_id)
    db.add(r)
    db.commit()
    _enqueue(db, r, by)
    return r


def create_personal(db: Session, *, kind: str, user, project_ids: list[str], period_start: date | None = None, period_end: date | None = None,
                    today: date | None = None) -> Report:
    """PHASE 8: a personal report over the given projects (already checked by the caller: myreport.create in each)."""
    k = KINDS.get(kind)
    if k is None or k.scope != "PERSONAL":
        raise ReportError("알 수 없는 개인 보고서 종류입니다.", 422)
    if not project_ids:
        raise ReportError("보고할 프로젝트가 없습니다. 프로젝트 구성원으로 등록되어야 합니다.", 422)
    today = today or date.today()
    if period_start and period_end and period_start > period_end:
        raise ReportError("시작일이 종료일보다 늦습니다.", 422)
    if not period_start and not period_end:
        period_start, period_end = default_period(kind, today)
    period_start, period_end = period_start or period_end, period_end or period_start
    if (period_end - period_start).days > 31:
        raise ReportError("개인 업무보고의 기간은 31일 이내로 정하세요.", 422)
    name = user.display_name or user.username
    names = [p.name for p in db.scalars(select(Project).where(Project.id.in_(project_ids)).order_by(Project.name))]
    scope = names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개"
    when = str(period_start) if period_start == period_end else f"{period_start} ~ {period_end}"
    r = Report(kind=kind, title=f"{k.label} — {name} · {scope} ({when})"[:300], project_id=project_ids[0] if len(project_ids) == 1 else None,
               project_ids=project_ids if len(project_ids) > 1 else None, assignee=name[:200], period_start=period_start, period_end=period_end,
               created_by=user.username, owner_user_id=user.id)
    db.add(r)
    db.commit()
    _enqueue(db, r, user.username)
    return r


def _editable(r: Report) -> None:
    if r.status == "FINAL":
        raise ReportError("확정된 보고서는 수정할 수 없습니다. 확정을 해제한 뒤 수정하세요.", 409)


def edit(db: Session, r: Report, *, sections: list[dict], title: str | None, note: str | None, base_version: int, by: str) -> ReportVersion:
    _editable(r)
    if base_version != r.current_version:
        raise ReportError(f"그 사이에 새 버전(v{r.current_version})이 생겼습니다. 새로고침한 뒤 다시 수정하세요.", 409)
    cur = version(db, r)
    if cur is None:
        raise ReportError("아직 초안이 없습니다.", 409)
    old = {s["key"]: s for s in cur.content.get("sections", [])}
    if {s["key"] for s in sections} != set(old):
        raise ReportError("섹션 구성이 맞지 않습니다.", 422)
    new_sections = []
    for s in sections:
        body = (s.get("body") or "").strip()
        if len(body) > MAX_BODY:
            raise ReportError("섹션 본문이 너무 깁니다.", 422)
        new_sections.append({"key": s["key"], "title": (s.get("title") or old[s["key"]]["title"]).strip()[:200], "body": body})
    new_title = (title or "").strip()[:300]
    title_changed = bool(new_title) and new_title != r.title
    if new_sections == cur.content.get("sections") and not title_changed:
        raise ReportError("바뀐 내용이 없습니다.", 422)
    if title_changed:
        r.title = new_title
    content = dict(cur.content) | {"sections": new_sections}
    return add_version(db, r, content, cur.sources, None, "USER", by, note=note)


def restore(db: Session, r: Report, n: int, by: str) -> ReportVersion:
    _editable(r)
    old = version(db, r, n)
    if old is None:
        raise ReportError("해당 버전을 찾을 수 없습니다.", 404)
    return add_version(db, r, old.content, old.sources, old.notes, "RESTORE", by, note=f"v{n}으로 되돌림", llm_model=old.llm_model)


def regenerate(db: Session, r: Report, by: str, confirm: bool) -> None:
    _editable(r)
    cur = version(db, r)
    if cur is not None and cur.origin in ("USER", "RESTORE") and not confirm:
        raise ReportError("현재 버전은 사용자가 수정한 내용입니다. 새 AI 초안은 새 버전으로 추가되며 수정본은 이력에 남습니다. 계속하려면 확인하세요.", 409)
    _enqueue(db, r, by)


def finalize(db: Session, r: Report) -> None:
    if r.status == "FINAL":
        raise ReportError("이미 확정된 보고서입니다.", 409)
    if not r.current_version:
        raise ReportError("초안이 없는 보고서는 확정할 수 없습니다.", 409)
    if r.generation == "PENDING":
        raise ReportError("초안을 만드는 중에는 확정할 수 없습니다.", 409)
    r.status, r.finalized_at, r.updated_at = "FINAL", utcnow(), utcnow()
    db.commit()


def reopen(db: Session, r: Report) -> None:
    if r.status != "FINAL":
        raise ReportError("확정된 보고서가 아닙니다.", 409)
    r.status, r.finalized_at, r.updated_at = "DRAFT", None, utcnow()
    db.commit()


def scope_of(db: Session, r: Report) -> tuple[list[str] | None, str | None]:
    """SI-K: (project ids, owner) a report covers. A meeting report follows its meeting; ids [] = no project (owner only);
    None = every active project (only an ADMIN creates those: for anyone else 'all' is stored as their own projects)."""
    if r.meeting_id and (m := db.get(Meeting, r.meeting_id)) is not None:
        return ([m.project_id] if m.project_id else []), m.created_by
    if r.project_id:
        return [r.project_id], r.created_by
    if r.project_ids:
        return list(r.project_ids), r.created_by
    if KINDS[r.kind].scope == "MEETING":  # its meeting is gone
        return [], r.created_by
    return None, r.created_by


PERSONAL_PERM = {"report.create": "myreport.create", "report.finalize": "myreport.create"}


def _personal_allowed(db: Session, user, r: Report, perm: str) -> bool:
    """PHASE 8: the owner works on it (myreport.create, and still sees every project it covers). Anyone else only reads a
    SUBMITTED (FINAL) one, and only as PM / PL (report.create) of every project it covers — never edits it."""
    from app.core import access  # noqa: PLC0415

    pids, _ = scope_of(db, r)
    pids = pids or []
    if user is not None and user.id == r.owner_user_id:
        need = PERSONAL_PERM.get(perm, perm)
        return bool(pids) and all(access.can(db, user, need, p) for p in pids)
    if perm != "project.view" or r.status != "FINAL" or not pids:
        return False
    return access.is_admin(user) or all(access.can(db, user, "report.create", p) for p in pids)


def allowed(db: Session, user, r: Report, perm: str) -> bool:
    """The permission in EVERY project the report covers (so it never shows another project's records)."""
    from app.core import access  # noqa: PLC0415

    if r.owner_user_id is not None or KINDS[r.kind].scope == "PERSONAL":
        return _personal_allowed(db, user, r, perm)
    if access.is_admin(user):
        return True
    pids, owner = scope_of(db, r)
    if pids is None:
        return False
    if not pids:
        return access.owns(user, owner)
    return all(access.can(db, user, perm, p) for p in pids)


def listing(db: Session, *, project: str | None = None, kind: str | None = None, status: str | None = None, visible=None) -> list[Report]:
    """`visible` (access.Visible, SI-K): only reports whose every project the user may see."""
    stmt = select(Report).order_by(Report.created_at.desc()).limit(500)
    if kind:
        stmt = stmt.where(Report.kind == kind)
    if status:
        stmt = stmt.where(Report.status == status)
    rows = list(db.scalars(stmt))
    if project == "none":  # several / all projects
        rows = [r for r in rows if r.project_id is None]
    elif project:  # its own reports + multi-project reports that list it
        rows = [r for r in rows if r.project_id == project or project in (r.project_ids or [])]
    if visible is not None:  # PHASE 8: a personal report follows its own rules, also for an ADMIN
        rows = [r for r in rows if (visible.all and r.owner_user_id is None) or allowed(db, visible.user, r, "project.view")]
    return rows
