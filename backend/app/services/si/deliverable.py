"""SI-F: deliverables (design docs/SI-B-design.md §2-5, §4-4).

A deliverable is metadata (type, people, due date, status); each file version is a knowledge document
(stored, checked, text-indexed and searchable by the existing document feature) referenced by
deliverable_versions. States: PLANNED → WRITING → REVIEW → (approval) APPROVED → SUBMITTED, REVIEW → REJECTED →
WRITING. A new file on an approved/submitted deliverable sends it back to REVIEW. The approval is decided by
the named approver or a PM. "Missing" = a required type whose phase has started but nothing is registered.
"""

from __future__ import annotations

from datetime import date
from typing import Any, BinaryIO

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import ApprovalRequest, Deliverable, DeliverableType, DeliverableVersion, KnowledgeDocument, Project, ProjectMember, ProjectPhase, User, utcnow
from app.services.si import SIError
from app.services.si import history as hist

STATUSES = ("PLANNED", "WRITING", "REVIEW", "APPROVED", "SUBMITTED", "REJECTED")
STATUS_LABEL = {"PLANNED": "작성 예정", "WRITING": "작성 중", "REVIEW": "검토", "APPROVED": "승인", "SUBMITTED": "제출 완료", "REJECTED": "반려"}
DONE = ("APPROVED", "SUBMITTED")
APPROVAL_KIND = "DELIVERABLE_APPROVAL"
PEOPLE = ("author", "reviewer", "approver")
FIELDS = ("title", "description", "type_id", "phase_id", "due_date", "required", "author_user_id", "author_name", "reviewer_user_id", "reviewer_name",
          "approver_user_id", "approver_name")

# (from, to) → (who besides wbs/deliv.edit holders may do it, note required)
#   who: "author" = the deliverable's author, "reviewer" = its reviewer, "approver" = approver/PM (see can_decide)
TRANSITIONS: dict[tuple[str, str], tuple[tuple[str, ...], bool]] = {
    ("PLANNED", "WRITING"): (("author",), False),
    ("WRITING", "REVIEW"): (("author",), False),
    ("REVIEW", "WRITING"): (("author", "reviewer"), True),  # taken back / sent back for rework
    ("REVIEW", "REJECTED"): (("approver",), True),
    ("REJECTED", "WRITING"): (("author",), False),
    ("APPROVED", "SUBMITTED"): ((), False),  # PM·PL record the submission to the customer
}


# ---- types ----------------------------------------------------------------------------------------------


def types_for(db: Session, project_id: str | None, *, include_inactive: bool = False) -> list[DeliverableType]:
    q = select(DeliverableType).where(or_(DeliverableType.project_id.is_(None), DeliverableType.project_id == project_id) if project_id else
                                      DeliverableType.project_id.is_(None))
    if not include_inactive:
        q = q.where(DeliverableType.active.is_(True))
    return list(db.scalars(q.order_by(DeliverableType.project_id.is_not(None), DeliverableType.seq, DeliverableType.name)))


def type_out(t: DeliverableType) -> dict:
    return {"id": t.id, "project_id": t.project_id, "code": t.code, "name": t.name, "default_phase": t.default_phase, "required_default": t.required_default,
            "seq": t.seq, "active": t.active, "common": t.project_id is None}


def add_type(db: Session, project_id: str, *, name: str, default_phase: str | None, required: bool, by: str) -> DeliverableType:
    name = (name or "").strip()
    if not name:
        raise SIError("유형 이름을 입력하세요.", 422)
    if any(t.name == name for t in types_for(db, project_id, include_inactive=True)):
        raise SIError("같은 이름의 유형이 이미 있습니다.", 409)
    n = (db.scalar(select(func.count()).select_from(DeliverableType).where(DeliverableType.project_id == project_id)) or 0) + 1
    t = DeliverableType(project_id=project_id, code=f"CUSTOM_{n}", name=name, default_phase=(default_phase or "").strip() or None, required_default=required,
                        seq=100 + n)
    db.add(t)
    db.flush()
    hist.record(db, project_id=project_id, target_type="DELIVERABLE_TYPE", target_id=t.id, field="name", old=None, new=name, by=by)
    db.commit()
    return t


# ---- deliverables -----------------------------------------------------------------------------------------


def get(db: Session, deliverable_id: str) -> Deliverable:
    d = db.get(Deliverable, deliverable_id)
    if d is None or d.deleted_at is not None:
        raise SIError("산출물을 찾을 수 없습니다.", 404)
    return d


def _check_people(db: Session, project_id: str, v: dict[str, Any]) -> None:
    for p in PEOPLE:
        uid = v.get(f"{p}_user_id")
        if uid and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == uid, ProjectMember.left_at.is_(None))):
            raise SIError("작성자·검토자·승인자는 프로젝트 구성원 중에서 고르세요 (구성원이 아니면 이름만 적으세요).", 422)


def _clean(db: Session, project_id: str, values: dict[str, Any]) -> dict[str, Any]:
    v = {k: values[k] for k in FIELDS if k in values}
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("산출물 이름을 입력하세요.", 422)
    for k in ("description", "author_name", "reviewer_name", "approver_name"):
        if k in v:
            v[k] = (v[k] or "").strip() or None
    if "type_id" in v:
        t = db.get(DeliverableType, v["type_id"])
        if t is None or not t.active or (t.project_id not in (None, project_id)):
            raise SIError("산출물 유형을 찾을 수 없습니다.", 422)
    if v.get("phase_id"):
        ph = db.get(ProjectPhase, v["phase_id"])
        if ph is None or ph.project_id != project_id or ph.deleted_at is not None:
            raise SIError("단계를 찾을 수 없습니다.", 422)
    _check_people(db, project_id, v)
    return v


def create(db: Session, project_id: str, values: dict[str, Any], *, by: str) -> Deliverable:
    if db.get(Project, project_id) is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    v = _clean(db, project_id, values)
    if "title" not in v or "type_id" not in v:
        raise SIError("산출물 이름과 유형을 입력하세요.", 422)
    if "required" not in v:
        v["required"] = db.get(DeliverableType, v["type_id"]).required_default
    d = Deliverable(project_id=project_id, created_by=by, status="PLANNED", **v)
    db.add(d)
    db.flush()
    hist.record(db, project_id=project_id, target_type="DELIVERABLE", target_id=d.id, field="title", old=None, new=d.title, by=by)
    db.commit()
    return d


def update(db: Session, d: Deliverable, values: dict[str, Any], *, by: str) -> Deliverable:
    v = _clean(db, d.project_id, values)
    hist.record_changes(db, d, v, project_id=d.project_id, target_type="DELIVERABLE", by=by)
    db.commit()
    return d


def delete(db: Session, d: Deliverable, *, by: str) -> None:
    if d.status in DONE:
        raise SIError("승인·제출된 산출물은 지울 수 없습니다.", 409)
    now = utcnow()
    hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="deleted_at", old=None, new=now, by=by)
    d.deleted_at = now  # the file versions stay as documents (searchable); only the deliverable is retired
    db.commit()


def role_of(d: Deliverable, user: User | None) -> set[str]:
    if user is None:
        return set()
    return {p for p in PEOPLE if getattr(d, f"{p}_user_id") == user.id}


def transition_rule(frm: str, to: str) -> tuple[tuple[str, ...], bool] | None:
    return TRANSITIONS.get((frm, to))


def transition(db: Session, d: Deliverable, to: str, *, note: str | None, by: str, submitted_at: date | None = None, submitted_to: str | None = None) -> Deliverable:
    if to == "APPROVED":
        raise SIError("승인은 승인 요청을 통해서만 합니다.", 422)
    rule = transition_rule(d.status, to)
    if rule is None:
        raise SIError(f"'{STATUS_LABEL.get(d.status, d.status)}'에서 '{STATUS_LABEL.get(to, to)}'(으)로 바꿀 수 없습니다.", 409)
    note = (note or "").strip() or None
    if rule[1] and not note:
        raise SIError("사유를 적으세요.", 422)
    if to == "REVIEW" and d.current_version < 1:
        raise SIError("파일을 올린 뒤 검토를 요청하세요.", 409)
    hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="status", old=d.status, new=to, by=by, evidence=note)
    d.status = to
    if to == "SUBMITTED":
        d.submitted_at = submitted_at or date.today()
        d.submitted_to = (submitted_to or "").strip() or None
        hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="submitted_at", old=None, new=d.submitted_at, by=by,
                    evidence=d.submitted_to)
    db.commit()
    return d


# ---- versions -------------------------------------------------------------------------------------------


def add_version(db: Session, d: Deliverable, *, stream: BinaryIO | None = None, filename: str | None = None, content_type: str | None = None,
                document_id: str | None = None, note: str | None = None, by: str) -> DeliverableVersion:
    """Upload a new file (checked and indexed as a project document) or use a document already uploaded to the project."""
    from app.services.knowledge import KnowledgeError  # noqa: PLC0415
    from app.services.knowledge import index as kindex  # noqa: PLC0415

    n = d.current_version + 1
    if document_id:
        doc = db.get(KnowledgeDocument, document_id)
        if doc is None or doc.project_id != d.project_id:
            raise SIError("이 프로젝트의 문서를 고르세요.", 422)
        if db.scalar(select(DeliverableVersion.id).where(DeliverableVersion.deliverable_id == d.id, DeliverableVersion.knowledge_document_id == doc.id)):
            raise SIError("이미 이 산출물의 버전으로 등록된 문서입니다.", 409)
    elif stream is not None:
        try:
            doc = kindex.save_upload(db, d.project_id, stream, filename, content_type, title=f"{d.title} v{n}", uploaded_by=by)
        except KnowledgeError as exc:
            raise SIError(str(exc), exc.status_code) from exc
    else:
        raise SIError("파일을 올리거나 등록된 문서를 고르세요.", 422)
    ver = DeliverableVersion(deliverable_id=d.id, version=n, knowledge_document_id=doc.id, note=(note or "").strip() or None, created_by=by)
    db.add(ver)
    hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="current_version", old=d.current_version, new=n, by=by,
                evidence=doc.original_filename)
    d.current_version = n
    nxt = {"PLANNED": "WRITING", "APPROVED": "REVIEW", "SUBMITTED": "REVIEW"}.get(d.status)
    if nxt:  # a new file on an approved / submitted deliverable needs review again
        hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="status", old=d.status, new=nxt, by=by,
                    source="SYSTEM", evidence=f"v{n} 업로드")
        d.status = nxt
    db.commit()
    return ver


def versions(db: Session, d: Deliverable) -> list[dict]:
    rows = db.execute(select(DeliverableVersion, KnowledgeDocument).join(KnowledgeDocument, KnowledgeDocument.id == DeliverableVersion.knowledge_document_id)
                      .where(DeliverableVersion.deliverable_id == d.id).order_by(DeliverableVersion.version.desc())).all()
    return [{"version": v.version, "document_id": doc.id, "filename": doc.original_filename, "file_type": doc.file_type, "size_bytes": doc.size_bytes,
             "text_status": doc.text_status, "note": v.note, "created_by": v.created_by, "created_at": v.created_at.isoformat()} for v, doc in rows]


def documents_in_use(db: Session, document_id: str) -> int:
    return db.scalar(select(func.count()).select_from(DeliverableVersion).where(DeliverableVersion.knowledge_document_id == document_id)) or 0


# ---- approval -------------------------------------------------------------------------------------------


def pending_approval(db: Session, d: Deliverable) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.kind == APPROVAL_KIND, ApprovalRequest.target_id == d.id, ApprovalRequest.status == "PENDING"))


def _fingerprint(db: Session, req: ApprovalRequest) -> Any:
    d = db.get(Deliverable, req.target_id)
    return None if d is None or d.deleted_at else [d.status, d.current_version, d.approver_user_id]


def _apply(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415

    if edits:
        raise ApprovalError("산출물 승인은 내용을 고쳐 승인할 수 없습니다.", 422)
    d = db.get(Deliverable, req.target_id)
    if d is None or d.deleted_at is not None or d.status != "REVIEW":
        raise ApprovalError("검토 상태의 산출물만 승인할 수 있습니다.", 409)
    by = req.decided_by or "unknown"
    hist.record(db, project_id=d.project_id, target_type="DELIVERABLE", target_id=d.id, field="status", old=d.status, new="APPROVED", by=by,
                source="APPROVAL", evidence=req.decision_note or f"v{d.current_version} 승인")
    d.status = "APPROVED"


def can_decide(db: Session, user: User | None, req: ApprovalRequest) -> bool:
    """The deliverable's named approver may decide (a PM always may: permission 'deliv.approve')."""
    d = db.get(Deliverable, req.target_id)
    return d is not None and user is not None and d.approver_user_id == user.id


def register_approval() -> None:
    from app.core import approvals  # noqa: PLC0415

    approvals.register(APPROVAL_KIND, approvals.Handler(apply=_apply, fingerprint=_fingerprint, permission="deliv.approve", can_decide=can_decide))


def request_approval(db: Session, d: Deliverable, *, by: str) -> ApprovalRequest:
    from app.core import approvals  # noqa: PLC0415

    if d.status != "REVIEW":
        raise SIError("검토 상태에서 승인을 요청할 수 있습니다.", 409)
    if pending_approval(db, d):
        raise SIError("이미 승인을 기다리는 요청이 있습니다.", 409)
    req = approvals.create(db, APPROVAL_KIND, title=f"{d.title} v{d.current_version} 승인", proposed={"status": "APPROVED", "version": d.current_version},
                           project_id=d.project_id, target_type="deliverable", target_id=d.id, requested_by=by)
    d.approval_request_id = req.id
    db.commit()
    return req


# ---- read / gaps ------------------------------------------------------------------------------------------


def _names(db: Session, uids: set[str]) -> dict[str, str]:
    return {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}


def out(d: Deliverable, types: dict[str, DeliverableType], names: dict[str, str], phases: dict[str, str], today: date) -> dict:
    t = types.get(d.type_id)
    person = lambda p: names.get(getattr(d, f"{p}_user_id") or "") or getattr(d, f"{p}_name")  # noqa: E731
    overdue = bool(d.due_date and d.due_date < today and d.status not in DONE)
    return {"id": d.id, "project_id": d.project_id, "type_id": d.type_id, "type_name": t.name if t else "?", "type_code": t.code if t else None,
            "title": d.title, "description": d.description, "phase_id": d.phase_id, "phase": phases.get(d.phase_id or ""),
            **{f"{p}_user_id": getattr(d, f"{p}_user_id") for p in PEOPLE}, **{f"{p}_name": getattr(d, f"{p}_name") for p in PEOPLE},
            **{p: person(p) for p in PEOPLE}, "due_date": d.due_date.isoformat() if d.due_date else None, "status": d.status,
            "status_label": STATUS_LABEL[d.status], "required": d.required, "current_version": d.current_version,
            "submitted_at": d.submitted_at.isoformat() if d.submitted_at else None, "submitted_to": d.submitted_to,
            "overdue": overdue, "days_overdue": (today - d.due_date).days if overdue else 0, "created_at": d.created_at.isoformat(),
            "updated_at": d.updated_at.isoformat()}


def list_for(db: Session, project_ids: list[str] | None, *, status: str | None = None, type_id: str | None = None, q: str | None = None,
             today: date | None = None) -> list[dict]:
    today = today or date.today()
    stmt = select(Deliverable).where(Deliverable.deleted_at.is_(None))
    if project_ids is not None:
        stmt = stmt.where(Deliverable.project_id.in_(project_ids))
    if status:
        stmt = stmt.where(Deliverable.status == status)
    if type_id:
        stmt = stmt.where(Deliverable.type_id == type_id)
    if q and q.strip():
        stmt = stmt.where(Deliverable.title.ilike(f"%{q.strip()}%"))
    rows = list(db.scalars(stmt.order_by(Deliverable.project_id, Deliverable.due_date.is_(None), Deliverable.due_date, Deliverable.created_at)))
    types = {t.id: t for t in db.scalars(select(DeliverableType))}
    names = _names(db, {getattr(d, f"{p}_user_id") for d in rows for p in PEOPLE} - {None})
    phases = {p.id: p.name for p in db.scalars(select(ProjectPhase).where(ProjectPhase.id.in_({d.phase_id for d in rows if d.phase_id})))}
    return [out(d, types, names, phases, today) for d in rows]


def gaps(db: Session, project_id: str, today: date | None = None) -> dict:
    """Overdue deliverables + required types whose phase has begun but nothing of that type is registered."""
    today = today or date.today()
    rows = list_for(db, [project_id], today=today)
    phases = list(db.scalars(select(ProjectPhase).where(ProjectPhase.project_id == project_id, ProjectPhase.deleted_at.is_(None)).order_by(ProjectPhase.seq)))
    started = {p.name: p for p in phases if p.status in ("IN_PROGRESS", "DONE") or (p.planned_start and p.planned_start <= today)}
    have = {r["type_id"] for r in rows}
    missing = []
    for t in types_for(db, project_id):
        if t.required_default and t.default_phase and t.default_phase in started and t.id not in have:
            ph = started[t.default_phase]
            missing.append({"type_id": t.id, "type_name": t.name, "phase": ph.name, "phase_id": ph.id,
                            "reason": f"‘{ph.name}’ 단계가 {'시작됐' if ph.status != 'DONE' else '끝났'}는데 {t.name}이(가) 등록되지 않았습니다."})
    overdue = [r for r in rows if r["overdue"]]
    return {"today": today.isoformat(), "judged": bool(phases), "note": None if phases else "프로젝트 단계가 없어 단계별 누락은 판단하지 않았습니다.",
            "missing": missing, "overdue": [{k: r[k] for k in ("id", "title", "type_name", "due_date", "days_overdue", "status", "status_label", "required")}
                                             for r in overdue],
            "counts": {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}, "total": len(rows),
            "required_done": sum(1 for r in rows if r["required"] and r["status"] in DONE), "required_total": sum(1 for r in rows if r["required"])}
