"""Role-based workspace PHASE 6: a project's technical environment (project_tech_env), edited by PM / PL (techenv.edit).

It is given to the AI as a short, always-included context (development support, work item AI panel). Every field is
optional; an empty environment is simply not mentioned. Changes are kept in entity_history (target TECH_ENV)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import ProjectTechEnv, utcnow
from app.services.si import history as hist

FIELDS: dict[str, tuple[str, int]] = {  # field → (label, max length)
    "language": ("언어", 100), "version": ("언어 · 런타임 버전", 100), "framework": ("프레임워크", 200), "runtime": ("실행 환경", 100),
    "database": ("데이터베이스", 100), "os": ("운영체제", 100), "platform": ("플랫폼 · 배포", 200), "network": ("네트워크 · 연동", 200),
    "conventions": ("코딩 규칙", 4000),
}
LIB_MAX, LIB_CHARS = 50, 100


class TechEnvError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def out(env: ProjectTechEnv | None, project_id: str) -> dict:
    d: dict[str, Any] = {"project_id": project_id, **{k: getattr(env, k) if env else None for k in FIELDS}}
    d["approved_libraries"] = list(env.approved_libraries or []) if env else []
    d["updated_by"] = env.updated_by if env else None
    d["updated_at"] = env.updated_at.isoformat() if env and env.updated_at else None
    d["empty"] = is_empty(env)
    d["labels"] = {k: v[0] for k, v in FIELDS.items()}
    return d


def is_empty(env: ProjectTechEnv | None) -> bool:
    return env is None or (not any(getattr(env, k) for k in FIELDS) and not env.approved_libraries)


def save(db: Session, project_id: str, values: dict[str, Any], *, by: str) -> ProjectTechEnv:
    clean: dict[str, Any] = {}
    for k, (label, n) in FIELDS.items():
        if k in values:
            v = (values[k] or "").strip()
            if len(v) > n:
                raise TechEnvError(f"{label}은(는) {n}자 이내로 적으세요.")
            clean[k] = v or None
    if "approved_libraries" in values:
        libs, seen = [], set()
        for x in values["approved_libraries"] or []:
            x = " ".join(str(x).split())
            if not x or x.lower() in seen:
                continue
            if len(x) > LIB_CHARS:
                raise TechEnvError(f"허용 라이브러리 이름은 {LIB_CHARS}자 이내로 적으세요.")
            seen.add(x.lower())
            libs.append(x)
        if len(libs) > LIB_MAX:
            raise TechEnvError(f"허용 라이브러리는 {LIB_MAX}개까지 적을 수 있습니다.")
        clean["approved_libraries"] = libs
    env = db.get(ProjectTechEnv, project_id)
    if env is None:
        env = ProjectTechEnv(project_id=project_id)
        db.add(env)
    changed = False
    for k, v in clean.items():
        old = getattr(env, k)
        if k == "approved_libraries":
            if (old or []) != v:
                hist.record(db, project_id=project_id, target_type="TECH_ENV", target_id=project_id, field=k, old=", ".join(old or []) or None,
                            new=", ".join(v) or None, by=by)
                changed = True
        elif hist.record(db, project_id=project_id, target_type="TECH_ENV", target_id=project_id, field=k, old=old, new=v, by=by):
            changed = True
        setattr(env, k, v)
    if changed or env.updated_at is None:
        env.updated_by, env.updated_at = by, utcnow()
    db.commit()
    return env


def as_text(env: ProjectTechEnv | None, limit: int = 900) -> str:
    """One short line for the AI (empty string when nothing is set)."""
    if is_empty(env):
        return ""
    parts = [f"{label}: {' '.join(str(getattr(env, k)).split())}" for k, (label, _) in FIELDS.items() if getattr(env, k)]
    if env.approved_libraries:
        parts.append("허용 라이브러리: " + ", ".join(env.approved_libraries))
    t = " · ".join(parts)
    return t if len(t) <= limit else t[: limit - 1] + "…"
