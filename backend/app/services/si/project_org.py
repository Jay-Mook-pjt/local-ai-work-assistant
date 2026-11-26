"""Project organisation (SI-C): members with project roles, phases, closing/reopening.
Every change is written to entity_history; the API layer adds the audit entry."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.access import PROJECT_ROLES, ROLE_LABEL
from app.models import Project, ProjectMember, ProjectPhase, User, utcnow
from app.services.si import SIError
from app.services.si import history as hist

DEFAULT_PHASES = ("착수", "분석", "설계", "개발", "테스트", "이행", "종료")
PHASE_STATUSES = ("PLANNED", "IN_PROGRESS", "DONE")


def _project(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    return p


# ---- members -------------------------------------------------------------------------------------------


def member_out(m: ProjectMember, u: User | None) -> dict:
    return {"id": m.id, "project_id": m.project_id, "user_id": m.user_id, "username": u.username if u else None,
            "display_name": (u.display_name or u.username) if u else None, "project_role": m.project_role,
            "role_label": ROLE_LABEL.get(m.project_role, m.project_role), "responsibility": m.responsibility,
            "joined_at": m.joined_at.isoformat(), "left_at": m.left_at.isoformat() if m.left_at else None, "active": m.left_at is None}


def members(db: Session, project_id: str, *, include_left: bool = False) -> list[dict]:
    _project(db, project_id)
    q = select(ProjectMember, User).join(User, User.id == ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    if not include_left:
        q = q.where(ProjectMember.left_at.is_(None))
    order = {r: i for i, r in enumerate(PROJECT_ROLES)}
    rows = sorted(db.execute(q).all(), key=lambda r: (r[0].left_at is not None, order.get(r[0].project_role, 9), r[1].username))
    return [member_out(m, u) for m, u in rows]


def _active_pms(db: Session, project_id: str) -> int:
    return db.scalar(select(func.count()).select_from(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.project_role == "PM",
                                                                           ProjectMember.left_at.is_(None))) or 0


def _check_role(role: str) -> None:
    if role not in PROJECT_ROLES:
        raise SIError(f"알 수 없는 프로젝트 역할입니다: {role}", 422)


def add_member(db: Session, project_id: str, *, user_id: str, project_role: str, responsibility: str | None, by: str) -> ProjectMember:
    _project(db, project_id)
    _check_role(project_role)
    u = db.get(User, user_id)
    if u is None or u.disabled:
        raise SIError("사용자를 찾을 수 없습니다.", 404)
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id))
    if m is not None and m.left_at is None:
        raise SIError("이미 이 프로젝트의 구성원입니다.", 409)
    if m is not None:  # rejoining: same row, history keeps the earlier period
        hist.record(db, project_id=project_id, target_type="PROJECT_MEMBER", target_id=m.id, field="left_at", old=m.left_at, new=None, by=by)
        hist.record(db, project_id=project_id, target_type="PROJECT_MEMBER", target_id=m.id, field="project_role", old=m.project_role, new=project_role, by=by)
        m.left_at, m.project_role, m.responsibility, m.joined_at = None, project_role, responsibility, utcnow()
    else:
        m = ProjectMember(project_id=project_id, user_id=user_id, project_role=project_role, responsibility=responsibility)
        db.add(m)
        db.flush()
        hist.record(db, project_id=project_id, target_type="PROJECT_MEMBER", target_id=m.id, field="project_role", old=None, new=project_role, by=by)
    db.commit()
    return m


def get_member(db: Session, project_id: str, member_id: str) -> ProjectMember:
    m = db.get(ProjectMember, member_id)
    if m is None or m.project_id != project_id:
        raise SIError("구성원을 찾을 수 없습니다.", 404)
    return m


def update_member(db: Session, project_id: str, member_id: str, *, values: dict[str, Any], by: str) -> ProjectMember:
    m = get_member(db, project_id, member_id)
    if m.left_at is not None:
        raise SIError("프로젝트에서 빠진 구성원입니다. 다시 추가하세요.", 409)
    if "project_role" in values:
        _check_role(values["project_role"])
        if m.project_role == "PM" and values["project_role"] != "PM" and _active_pms(db, project_id) <= 1:
            raise SIError("프로젝트에는 PM이 한 명 이상 있어야 합니다. 다른 PM을 먼저 지정하세요.", 409)
    hist.record_changes(db, m, values, project_id=project_id, target_type="PROJECT_MEMBER", by=by)
    db.commit()
    return m


def remove_member(db: Session, project_id: str, member_id: str, *, by: str) -> ProjectMember:
    m = get_member(db, project_id, member_id)
    if m.left_at is not None:
        raise SIError("이미 프로젝트에서 빠진 구성원입니다.", 409)
    if m.project_role == "PM" and _active_pms(db, project_id) <= 1:
        raise SIError("마지막 PM은 뺄 수 없습니다. 다른 PM을 먼저 지정하세요.", 409)
    now = utcnow()
    hist.record(db, project_id=project_id, target_type="PROJECT_MEMBER", target_id=m.id, field="left_at", old=None, new=now, by=by)
    m.left_at = now
    db.commit()
    return m


def add_creator(db: Session, project_id: str, user: User | None) -> None:
    """The user who creates a project becomes its PM."""
    if user is None:
        return
    db.add(ProjectMember(project_id=project_id, user_id=user.id, project_role="PM"))
    db.commit()


def leaders(db: Session, project_ids: list[str]) -> dict[str, dict[str, list[str]]]:
    """{project_id: {"PM": [names], "PL": [names], "count": n}} of active members."""
    out: dict[str, dict[str, Any]] = {pid: {"PM": [], "PL": [], "count": 0} for pid in project_ids}
    if not project_ids:
        return out
    rows = db.execute(select(ProjectMember.project_id, ProjectMember.project_role, User.username, User.display_name).join(User, User.id == ProjectMember.user_id)
                      .where(ProjectMember.project_id.in_(project_ids), ProjectMember.left_at.is_(None)).order_by(User.username)).all()
    for pid, role, uname, dname in rows:
        out[pid]["count"] += 1
        if role in ("PM", "PL"):
            out[pid][role].append(dname or uname)
    return out


# ---- phases --------------------------------------------------------------------------------------------


def phase_out(ph: ProjectPhase) -> dict:
    return {"id": ph.id, "project_id": ph.project_id, "name": ph.name, "seq": ph.seq, "status": ph.status,
            "planned_start": ph.planned_start.isoformat() if ph.planned_start else None, "planned_end": ph.planned_end.isoformat() if ph.planned_end else None,
            "actual_start": ph.actual_start.isoformat() if ph.actual_start else None, "actual_end": ph.actual_end.isoformat() if ph.actual_end else None}


def phases(db: Session, project_id: str) -> list[ProjectPhase]:
    _project(db, project_id)
    return list(db.scalars(select(ProjectPhase).where(ProjectPhase.project_id == project_id, ProjectPhase.deleted_at.is_(None))
                           .order_by(ProjectPhase.seq, ProjectPhase.created_at)))


def current_phase(rows: list[ProjectPhase]) -> ProjectPhase | None:
    """The first phase in progress (phases are entered by the user, never inferred from dates)."""
    return next((p for p in rows if p.status == "IN_PROGRESS"), None)


def _check_phase(values: dict[str, Any], ph: ProjectPhase | None = None) -> None:
    if "status" in values and values["status"] not in PHASE_STATUSES:
        raise SIError(f"알 수 없는 단계 상태입니다: {values['status']}", 422)
    for a, b, label in (("planned_start", "planned_end", "계획"), ("actual_start", "actual_end", "실적")):
        s = values.get(a, getattr(ph, a, None) if ph else None)
        e = values.get(b, getattr(ph, b, None) if ph else None)
        if isinstance(s, date) and isinstance(e, date) and s > e:
            raise SIError(f"{label} 시작일이 종료일보다 늦습니다.", 422)


def add_phase(db: Session, project_id: str, *, values: dict[str, Any], by: str) -> ProjectPhase:
    rows = phases(db, project_id)
    _check_phase(values)
    seq = values.pop("seq", None)
    ph = ProjectPhase(project_id=project_id, seq=seq if seq is not None else (max((p.seq for p in rows), default=0) + 1), **values)
    db.add(ph)
    db.flush()
    hist.record(db, project_id=project_id, target_type="PROJECT_PHASE", target_id=ph.id, field="name", old=None, new=ph.name, by=by)
    db.commit()
    return ph


def apply_template(db: Session, project_id: str, *, by: str) -> list[ProjectPhase]:
    if phases(db, project_id):
        raise SIError("이미 단계가 있습니다. 기본 단계는 단계가 없을 때만 넣을 수 있습니다.", 409)
    for i, name in enumerate(DEFAULT_PHASES, start=1):
        ph = ProjectPhase(project_id=project_id, name=name, seq=i)
        db.add(ph)
        db.flush()
        hist.record(db, project_id=project_id, target_type="PROJECT_PHASE", target_id=ph.id, field="name", old=None, new=name, by=by, source="SYSTEM")
    db.commit()
    return phases(db, project_id)


def get_phase(db: Session, project_id: str, phase_id: str) -> ProjectPhase:
    ph = db.get(ProjectPhase, phase_id)
    if ph is None or ph.project_id != project_id or ph.deleted_at is not None:
        raise SIError("단계를 찾을 수 없습니다.", 404)
    return ph


def update_phase(db: Session, project_id: str, phase_id: str, *, values: dict[str, Any], by: str) -> ProjectPhase:
    ph = get_phase(db, project_id, phase_id)
    _check_phase(values, ph)
    hist.record_changes(db, ph, values, project_id=project_id, target_type="PROJECT_PHASE", by=by)
    db.commit()
    return ph


def delete_phase(db: Session, project_id: str, phase_id: str, *, by: str) -> None:
    ph = get_phase(db, project_id, phase_id)
    now = utcnow()
    hist.record(db, project_id=project_id, target_type="PROJECT_PHASE", target_id=ph.id, field="deleted_at", old=None, new=now, by=by)
    ph.deleted_at = now
    db.commit()


# ---- closing -------------------------------------------------------------------------------------------


def close(db: Session, project_id: str, *, note: str | None, by: str) -> Project:
    p = _project(db, project_id)
    if p.closed_at is not None:
        raise SIError("이미 종료된 프로젝트입니다.", 409)
    if p.status == "ARCHIVED":
        raise SIError("보관된 프로젝트는 종료할 수 없습니다. 보관을 먼저 해제하세요.", 409)
    now = utcnow()
    hist.record_changes(db, p, {"status": "COMPLETED", "closed_at": now, "closing_note": (note or "").strip() or None},
                        project_id=project_id, target_type="PROJECT", by=by)
    db.commit()
    return p


def reopen(db: Session, project_id: str, *, by: str) -> Project:
    p = _project(db, project_id)
    if p.closed_at is None:
        raise SIError("종료되지 않은 프로젝트입니다.", 409)
    hist.record_changes(db, p, {"status": "IN_PROGRESS", "closed_at": None}, project_id=project_id, target_type="PROJECT", by=by)
    db.commit()  # the closing note is kept; the history shows when it was closed and reopened
    return p
