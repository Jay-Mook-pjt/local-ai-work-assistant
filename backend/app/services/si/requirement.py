"""SI-E: requirements (design docs/SI-B-design.md §2-4, §4-1).

States: DRAFT → REVIEW → (approval request) APPROVED → IN_PROGRESS → IMPLEMENTED → VERIFIED, plus REJECTED and
DEFERRED. APPROVED only through an approval request decided by a PM/PL (req.approve); every other move is a
user action checked against TRANSITIONS. Versions: the content of each APPROVED version is stored in
requirement_versions and never changed; changing approved content opens the next version (status back to
REVIEW, a reason is required). Nothing here is done by AI.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ApprovalRequest, EntityHistory, Project, ProjectMember, Requirement, RequirementVersion, User, utcnow
from app.services.si import SIError, ids
from app.services.si import history as hist

CATEGORIES = ("FUNCTIONAL", "NON_FUNCTIONAL", "INTERFACE", "DATA", "SECURITY", "PERFORMANCE", "OTHER")
CATEGORY_LABEL = {"FUNCTIONAL": "기능", "NON_FUNCTIONAL": "비기능", "INTERFACE": "인터페이스", "DATA": "데이터", "SECURITY": "보안", "PERFORMANCE": "성능", "OTHER": "기타"}
PRIORITIES = ("HIGH", "MEDIUM", "LOW")
STATUSES = ("DRAFT", "REVIEW", "APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED", "REJECTED", "DEFERRED")
STATUS_LABEL = {"DRAFT": "초안", "REVIEW": "검토", "APPROVED": "승인", "IN_PROGRESS": "진행 중", "IMPLEMENTED": "구현 완료", "VERIFIED": "검증 완료",
                "REJECTED": "기각", "DEFERRED": "보류"}
APPROVED_LIKE = ("APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED")
CONTENT = ("title", "description", "acceptance_criteria", "category", "priority")
SOURCES = ("MANUAL", "MEETING", "DOCUMENT", "CHANGE_REQUEST")
APPROVAL_KIND = "REQ_APPROVAL"

# (from, to) → (permission, note required). REVIEW → APPROVED is not here: only an approval request does it.
TRANSITIONS: dict[tuple[str, str], tuple[str, bool]] = {
    ("DRAFT", "REVIEW"): ("req.edit", False),
    ("REVIEW", "DRAFT"): ("req.edit", False),
    ("DRAFT", "DEFERRED"): ("req.edit", True),
    ("REVIEW", "DEFERRED"): ("req.edit", True),
    ("APPROVED", "DEFERRED"): ("req.edit", True),
    ("DEFERRED", "REVIEW"): ("req.edit", False),
    ("REVIEW", "REJECTED"): ("req.approve", True),
    ("REJECTED", "DRAFT"): ("req.edit", False),
    ("APPROVED", "IN_PROGRESS"): ("req.edit", False),
    ("IN_PROGRESS", "IMPLEMENTED"): ("req.edit", False),
    # SI-I: a passing validating test is the basis; without one the user must give their own (see transition)
    ("IMPLEMENTED", "VERIFIED"): ("req.edit", False),
    ("IMPLEMENTED", "IN_PROGRESS"): ("req.rollback", True),
    ("VERIFIED", "IN_PROGRESS"): ("req.rollback", True),
}


def get(db: Session, requirement_id: str) -> Requirement:
    r = db.get(Requirement, requirement_id)
    if r is None or r.deleted_at is not None:
        raise SIError("요구사항을 찾을 수 없습니다.", 404)
    return r


def snapshot(r: Requirement) -> dict[str, Any]:
    return {k: getattr(r, k) for k in CONTENT}


def _clean(values: dict[str, Any]) -> dict[str, Any]:
    v = dict(values)
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("요구사항 제목을 입력하세요.", 422)
    for k in ("description",):
        if k in v:
            v[k] = (v[k] or "").strip()
    for k in ("acceptance_criteria", "owner_name"):
        if k in v:
            v[k] = (v[k] or "").strip() or None
    if "category" in v and v["category"] not in CATEGORIES:
        raise SIError(f"알 수 없는 분류입니다: {v['category']}", 422)
    if "priority" in v and v["priority"] not in PRIORITIES:
        raise SIError(f"알 수 없는 우선순위입니다: {v['priority']}", 422)
    return v


def _check_owner(db: Session, project_id: str, user_id: str | None) -> None:
    if user_id and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id,
                                                                ProjectMember.left_at.is_(None))):
        raise SIError("담당자는 프로젝트 구성원 중에서 고르세요.", 422)


def create(db: Session, project_id: str, values: dict[str, Any], *, by: str, commit: bool = True) -> Requirement:
    """commit=False: inside a caller's transaction (an approval applying a meeting candidate)."""
    if db.get(Project, project_id) is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    v = _clean({k: values[k] for k in (*CONTENT, "owner_user_id", "owner_name", "source", "source_ref") if k in values})
    if "title" not in v:
        raise SIError("요구사항 제목을 입력하세요.", 422)
    if v.get("source", "MANUAL") not in SOURCES:
        raise SIError(f"알 수 없는 출처입니다: {v['source']}", 422)
    _check_owner(db, project_id, v.get("owner_user_id"))

    def make() -> Requirement:
        n = ids.next_no(db, Requirement, Requirement.req_no, project_id)
        r = Requirement(project_id=project_id, req_no=n, req_code=ids.code("REQ", n), created_by=by, status="DRAFT", **v)
        db.add(r)
        return r

    r = make() if not commit else ids.issue(db, make)
    db.flush()
    hist.record(db, project_id=project_id, target_type="REQUIREMENT", target_id=r.id, field="title", old=None, new=r.title, by=by,
                source="APPROVAL" if not commit else "USER")
    if commit:
        db.commit()
    return r


def update(db: Session, r: Requirement, values: dict[str, Any], *, by: str, reason: str | None = None, change_request_id: str | None = None) -> Requirement:
    """Content of an approved requirement → next version (REVIEW), with a reason. Owner changes never open a version."""
    v = _clean({k: values[k] for k in (*CONTENT, "owner_user_id", "owner_name") if k in values})
    if "owner_user_id" in v:
        _check_owner(db, r.project_id, v["owner_user_id"])
    content_changed = [k for k in CONTENT if k in v and v[k] != getattr(r, k)]
    reason = (reason or "").strip() or None
    if content_changed and r.status in APPROVED_LIKE:
        if not reason:
            raise SIError("승인된 요구사항의 내용을 바꾸려면 변경 사유를 적으세요. 새 버전으로 다시 검토·승인을 받습니다.", 422)
        hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="current_version", old=r.current_version,
                    new=r.current_version + 1, by=by, evidence=reason)
        hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="status", old=r.status, new="REVIEW", by=by, evidence=reason)
        r.current_version += 1
        r.status = "REVIEW"
        r.change_request_id = change_request_id
    for k, val in v.items():
        hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field=k, old=getattr(r, k), new=val, by=by, evidence=reason)
        setattr(r, k, val)
    db.commit()
    return r


def transition_rule(frm: str, to: str) -> tuple[str, bool] | None:
    return TRANSITIONS.get((frm, to))


def transition(db: Session, r: Requirement, to: str, *, note: str | None, by: str) -> Requirement:
    if to not in STATUSES:
        raise SIError(f"알 수 없는 상태입니다: {to}", 422)
    if to == "APPROVED":
        raise SIError("승인은 승인 요청을 통해서만 합니다.", 422)
    rule = transition_rule(r.status, to)
    if rule is None:
        raise SIError(f"'{STATUS_LABEL[r.status]}'에서 '{STATUS_LABEL[to]}'(으)로 바꿀 수 없습니다.", 409)
    note = (note or "").strip() or None
    if rule[1] and not note:
        raise SIError("이 상태로 바꾸려면 사유(근거)를 적으세요.", 422)
    if to == "VERIFIED":
        note = _verification_basis(db, r, note)
    hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="status", old=r.status, new=to, by=by, evidence=note)
    r.status = to
    db.commit()
    return r


def _verification_basis(db: Session, r: Requirement, note: str | None) -> str:
    """SI-I (design §4-1): verified = a validating test case whose latest result is PASS and none FAIL. Otherwise the user's reason
    is required (and recorded as such)."""
    from app.services.si import quality  # noqa: PLC0415

    v = quality.verification(db, r)
    if v["passed"]:
        basis = "검증 테스트 통과: " + ", ".join(c["tc_code"] for c in v["cases"] if c["latest_result"] == "PASS")
        return f"{basis} — {note}" if note else basis
    if not note:
        why = {"NO_TEST": "연결된 검증 테스트 케이스가 없습니다", "FAIL": "최근 결과가 실패인 검증 테스트가 있습니다",
               "BLOCKED": "검증 테스트가 차단 상태입니다", "NOT_RUN": "검증 테스트를 아직 수행하지 않았습니다"}[v["state"]]
        raise SIError(f"{why}. 테스트 없이 검증 완료로 바꾸려면 사유(근거)를 적으세요.", 422)
    return f"테스트 통과 없이 검증 ({v['state_label']}): {note}"


def delete(db: Session, r: Requirement, *, by: str) -> None:
    if r.status not in ("DRAFT", "REJECTED"):
        raise SIError("초안·기각 상태만 지울 수 있습니다. 진행하지 않을 요구사항은 '보류'로 바꾸세요.", 409)
    now = utcnow()
    hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="deleted_at", old=None, new=now, by=by)
    r.deleted_at = now
    db.commit()


# ---- approval -------------------------------------------------------------------------------------------


def pending_approval(db: Session, r: Requirement) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.kind == APPROVAL_KIND, ApprovalRequest.target_id == r.id,
                                                   ApprovalRequest.status == "PENDING"))


def _fingerprint(db: Session, req: ApprovalRequest) -> Any:
    r = db.get(Requirement, req.target_id)
    return None if r is None or r.deleted_at else [r.status, r.current_version, snapshot(r)]


def _working_reason(db: Session, r: Requirement) -> str | None:
    h = db.scalar(select(EntityHistory).where(EntityHistory.target_type == "REQUIREMENT", EntityHistory.target_id == r.id,
                                              EntityHistory.field == "current_version", EntityHistory.new_value == str(r.current_version))
                  .order_by(EntityHistory.at.desc()))
    return h.evidence if h else None


def _apply(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415

    if edits:
        raise ApprovalError("요구사항 승인은 내용을 고쳐 승인할 수 없습니다. 내용을 고친 뒤 다시 승인 요청하세요.", 422)
    r = db.get(Requirement, req.target_id)
    if r is None or r.deleted_at is not None or r.status != "REVIEW":
        raise ApprovalError("검토 상태의 요구사항만 승인할 수 있습니다.", 409)
    by = req.decided_by or "unknown"
    db.add(RequirementVersion(requirement_id=r.id, version=r.current_version, snapshot=snapshot(r), change_reason=_working_reason(db, r),
                              change_request_id=r.change_request_id, approved_by=by))
    hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="status", old=r.status, new="APPROVED", by=by,
                source="APPROVAL", evidence=req.decision_note)
    r.status, r.change_request_id = "APPROVED", None


def register_approval() -> None:
    from app.core import approvals  # noqa: PLC0415

    approvals.register(APPROVAL_KIND, approvals.Handler(apply=_apply, fingerprint=_fingerprint, permission="req.approve"))


def request_approval(db: Session, r: Requirement, *, by: str) -> ApprovalRequest:
    from app.core import approvals  # noqa: PLC0415

    if r.status != "REVIEW":
        raise SIError("검토 상태에서 승인을 요청할 수 있습니다. 먼저 '검토'로 바꾸세요.", 409)
    if pending_approval(db, r):
        raise SIError("이미 승인을 기다리는 요청이 있습니다.", 409)
    req = approvals.create(db, APPROVAL_KIND, title=f"{r.req_code} {r.title} (v{r.current_version}) 승인", proposed={"status": "APPROVED",
                           "version": r.current_version, "snapshot": snapshot(r)}, project_id=r.project_id, target_type="requirement",
                           target_id=r.id, requested_by=by, evidence={"reason": _working_reason(db, r)})
    r.approval_request_id = req.id
    db.commit()
    return req


# ---- read ---------------------------------------------------------------------------------------------


def out(db: Session, r: Requirement, names: dict[str, str] | None = None) -> dict:
    names = names if names is not None else ({r.owner_user_id: _name(db, r.owner_user_id)} if r.owner_user_id else {})
    return {"id": r.id, "project_id": r.project_id, "req_no": r.req_no, "req_code": r.req_code, "title": r.title, "description": r.description,
            "acceptance_criteria": r.acceptance_criteria, "category": r.category, "category_label": CATEGORY_LABEL[r.category], "priority": r.priority,
            "owner_user_id": r.owner_user_id, "owner": names.get(r.owner_user_id or "") or r.owner_name, "owner_name": r.owner_name,
            "status": r.status, "status_label": STATUS_LABEL[r.status], "current_version": r.current_version, "change_request_id": r.change_request_id,
            "source": r.source, "source_ref": r.source_ref, "created_by": r.created_by, "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat()}


def _name(db: Session, uid: str | None) -> str | None:
    u = db.get(User, uid) if uid else None
    return (u.display_name or u.username) if u else None


def list_for(db: Session, project_ids: list[str] | None, *, status: str | None = None, category: str | None = None, q: str | None = None) -> list[dict]:
    stmt = select(Requirement).where(Requirement.deleted_at.is_(None))
    if project_ids is not None:
        stmt = stmt.where(Requirement.project_id.in_(project_ids))
    if status:
        stmt = stmt.where(Requirement.status == status)
    if category:
        stmt = stmt.where(Requirement.category == category)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(Requirement.title.ilike(pat), Requirement.description.ilike(pat), Requirement.req_code.ilike(pat)))
    rows = list(db.scalars(stmt.order_by(Requirement.project_id, Requirement.req_no)))
    uids = {r.owner_user_id for r in rows if r.owner_user_id}
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    return [out(db, r, names) for r in rows]


def versions(db: Session, r: Requirement) -> list[dict]:
    rows = db.scalars(select(RequirementVersion).where(RequirementVersion.requirement_id == r.id).order_by(RequirementVersion.version.desc()))
    return [{"version": v.version, "snapshot": v.snapshot, "change_reason": v.change_reason, "change_request_id": v.change_request_id,
             "approved_by": v.approved_by, "approved_at": v.created_at.isoformat()} for v in rows]


def diff_from_approved(db: Session, r: Requirement) -> list[dict]:
    """Fields of the working version that differ from the last approved one."""
    last = db.scalar(select(RequirementVersion).where(RequirementVersion.requirement_id == r.id).order_by(RequirementVersion.version.desc()))
    if last is None:
        return []
    cur = snapshot(r)
    return [{"field": k, "approved": last.snapshot.get(k), "current": cur[k]} for k in CONTENT if last.snapshot.get(k) != cur[k]]
