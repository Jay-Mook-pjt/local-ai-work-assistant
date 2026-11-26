"""SI-E: change requests and their impact (design docs/SI-B-design.md §2-4, §4-2).

Flow: DRAFT → SUBMITTED → REVIEW → (approval request, PM) APPROVED → IMPLEMENTED; REJECTED (PM, with a reason),
WITHDRAWN. The user names what the change is about (direct targets, depth 0). "Analyse" walks the CONFIRMED
traceability links from those targets (up to 2 steps) and adds what may be affected as PROPOSED impacts
(origin RULE) with the path that led there; a PM/PL confirms or dismisses each one. An approval request
needs every proposal reviewed. When the PM approves: confirmed impacts become CHANGED_BY links, approved
requirements named as MODIFY open their next version (back to REVIEW — not approved automatically), and
WBS impacts are listed for the PM to re-plan (the WBS itself is not changed).
The LLM-based analysis is SI-H; nothing here is decided by AI.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ApprovalRequest, ChangeImpact, ChangeRequest, Project, Requirement, utcnow
from app.services.si import SIError, ids, trace, wbs
from app.services.si import history as hist
from app.services.si import requirement as reqs

TYPES = ("SCOPE_ADD", "SCOPE_CHANGE", "SCOPE_REMOVE", "SCHEDULE", "TECHNICAL", "OTHER")
TYPE_LABEL = {"SCOPE_ADD": "범위 추가", "SCOPE_CHANGE": "범위 변경", "SCOPE_REMOVE": "범위 축소", "SCHEDULE": "일정 변경", "TECHNICAL": "기술 변경", "OTHER": "기타"}
STATUSES = ("DRAFT", "SUBMITTED", "ANALYZING", "REVIEW", "APPROVED", "REJECTED", "WITHDRAWN", "IMPLEMENTED")  # ANALYZING: SI-H (LLM job)
STATUS_LABEL = {"DRAFT": "작성 중", "SUBMITTED": "제출", "ANALYZING": "분석 중", "REVIEW": "검토", "APPROVED": "승인", "REJECTED": "기각",
                "WITHDRAWN": "철회", "IMPLEMENTED": "반영 완료"}
IMPACT_KINDS = ("MODIFY", "ADD", "REMOVE", "RETEST", "RESCHEDULE", "REVIEW")
IMPACT_LABEL = {"MODIFY": "수정", "ADD": "추가", "REMOVE": "삭제", "RETEST": "재테스트", "RESCHEDULE": "일정 조정", "REVIEW": "검토 필요"}
IMPACT_TYPES = ("REQUIREMENT", "WBS", "TASK", "DELIVERABLE", "TEST_CASE", "DECISION")  # what a change can affect
CONTENT = ("title", "cr_type", "reason", "description", "before_text", "after_text", "requester_name", "requested_at", "estimated_days")
MAX_DEPTH = 2
CONFIDENCE = {1: 0.8, 2: 0.6}
APPROVAL_KIND = "CR_APPROVAL"
OPEN = ("DRAFT", "SUBMITTED", "REVIEW")

# (from, to) → (permission, note required, the requester may do it on their own request)
TRANSITIONS: dict[tuple[str, str], tuple[str, bool, bool]] = {
    ("DRAFT", "SUBMITTED"): ("cr.edit", False, True),
    ("SUBMITTED", "REVIEW"): ("cr.edit", False, False),
    ("DRAFT", "WITHDRAWN"): ("cr.edit", True, True),
    ("SUBMITTED", "WITHDRAWN"): ("cr.edit", True, True),
    ("REVIEW", "WITHDRAWN"): ("cr.edit", True, True),
    ("REVIEW", "REJECTED"): ("cr.approve", True, False),
    ("APPROVED", "IMPLEMENTED"): ("cr.edit", False, False),
}


def get(db: Session, cr_id: str) -> ChangeRequest:
    c = db.get(ChangeRequest, cr_id)
    if c is None or c.deleted_at is not None:
        raise SIError("변경 요청을 찾을 수 없습니다.", 404)
    return c


def _clean(values: dict[str, Any]) -> dict[str, Any]:
    v = {k: values[k] for k in CONTENT if k in values}
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("변경 요청 제목을 입력하세요.", 422)
    for k in ("reason", "description", "requester_name"):
        if k in v:
            v[k] = (v[k] or "").strip()
    for k in ("before_text", "after_text"):
        if k in v:
            v[k] = (v[k] or "").strip() or None
    if "cr_type" in v and v["cr_type"] not in TYPES:
        raise SIError(f"알 수 없는 변경 유형입니다: {v['cr_type']}", 422)
    if v.get("estimated_days") is not None and not 0 <= int(v["estimated_days"]) <= 365:
        raise SIError("추가 작업 일수는 0~365일이어야 합니다.", 422)
    return v


def _target(db: Session, project_id: str, type_: str, oid: str) -> trace.Obj:
    if type_ not in IMPACT_TYPES:
        raise SIError(f"변경 영향 대상이 될 수 없는 유형입니다: {trace.TYPE_LABEL.get(type_, type_)}", 422)
    o = trace.resolve(db, type_, oid) if type_ in trace.RESOLVERS else None
    if o is None:
        raise SIError("대상을 찾을 수 없습니다.", 404)
    if o.project_id != project_id:
        raise SIError("같은 프로젝트의 대상만 지정할 수 있습니다.", 422)
    return o


def create(db: Session, project_id: str, values: dict[str, Any], *, targets: list[dict], by: str, user_id: str | None, commit: bool = True,
           source: str = "MANUAL", source_ref: dict | None = None) -> ChangeRequest:
    if db.get(Project, project_id) is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    v = _clean(values)
    if "title" not in v:
        raise SIError("변경 요청 제목을 입력하세요.", 422)
    objs = [(_target(db, project_id, t["type"], t["id"]), t.get("impact_kind") or "MODIFY", (t.get("description") or "").strip()) for t in targets]
    for _o, kind, _d in objs:
        if kind not in IMPACT_KINDS:
            raise SIError(f"알 수 없는 영향 종류입니다: {kind}", 422)

    requested_at = v.pop("requested_at", None) or date.today()

    def make() -> ChangeRequest:
        n = ids.next_no(db, ChangeRequest, ChangeRequest.cr_no, project_id)
        c = ChangeRequest(project_id=project_id, cr_no=n, cr_code=ids.code("CR", n), created_by=by, requested_by=user_id, status="DRAFT",
                          requested_at=requested_at, source=source, source_ref=source_ref, **v)
        db.add(c)
        return c

    c = make() if not commit else ids.issue(db, make)
    db.flush()
    seen = set()
    for o, kind, desc in objs:
        if (o.type, o.id) in seen:
            continue
        seen.add((o.type, o.id))
        db.add(ChangeImpact(change_request_id=c.id, target_type=o.type, target_id=o.id, impact_kind=kind, description=desc, origin="USER", depth=0,
                            status="CONFIRMED", confirmed_by=by, confirmed_at=utcnow()))
    hist.record(db, project_id=project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="title", old=None, new=c.title, by=by,
                source="APPROVAL" if not commit else "USER")
    if commit:
        db.commit()
    return c


def is_requester(c: ChangeRequest, username: str) -> bool:
    return c.created_by == username


def update(db: Session, c: ChangeRequest, values: dict[str, Any], *, by: str) -> ChangeRequest:
    if c.status not in OPEN:
        raise SIError("승인·기각·철회된 변경 요청은 고칠 수 없습니다.", 409)
    v = _clean(values)
    hist.record_changes(db, c, v, project_id=c.project_id, target_type="CHANGE_REQUEST", by=by)
    db.commit()
    return c


def transition_rule(frm: str, to: str) -> tuple[str, bool, bool] | None:
    return TRANSITIONS.get((frm, to))


def transition(db: Session, c: ChangeRequest, to: str, *, note: str | None, by: str) -> ChangeRequest:
    if to == "APPROVED":
        raise SIError("승인은 승인 요청을 통해서만 합니다.", 422)
    rule = transition_rule(c.status, to)
    if rule is None:
        raise SIError(f"'{STATUS_LABEL.get(c.status, c.status)}'에서 '{STATUS_LABEL.get(to, to)}'(으)로 바꿀 수 없습니다.", 409)
    note = (note or "").strip() or None
    if rule[1] and not note:
        raise SIError("사유를 적으세요.", 422)
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="status", old=c.status, new=to, by=by, evidence=note)
    c.status = to
    if to in ("REJECTED", "WITHDRAWN"):
        c.decided_by, c.decided_at, c.decision_note = by, utcnow(), note
    db.commit()
    return c


# ---- impacts --------------------------------------------------------------------------------------------


def _neighbours(db: Session, project_id: str, o: trace.Obj) -> list[tuple[str, str, str, str]]:
    """(type, id, relation, impact_kind) reachable from o along CONFIRMED links, by what the relation means."""
    out = []
    for link in trace.links_of(db, project_id, o.type, o.id, include_proposed=False)["links"]:
        rel, d, other = link["relation"], link["direction"], link["other"]
        t = other["type"]
        kind = None
        if o.type == "REQUIREMENT":
            if rel == "IMPLEMENTS" and d == "in":
                kind = {"WBS": "RESCHEDULE", "TASK": "MODIFY", "DELIVERABLE": "REVIEW"}.get(t)
            elif rel == "VALIDATES" and d == "in" and t == "TEST_CASE":
                kind = "RETEST"
            elif t == "REQUIREMENT" and (rel in ("DEPENDS_ON", "RELATED_TO") or (rel == "DERIVED_FROM" and d == "in")):
                kind = "REVIEW"
        elif o.type == "WBS":
            if rel == "DEPENDS_ON" and d == "in" and t == "WBS":
                kind = "RESCHEDULE"  # a successor waits for this one
            elif rel == "IMPLEMENTS" and d == "in" and t == "TASK":
                kind = "MODIFY"
        elif o.type == "TASK":
            if rel == "IMPLEMENTS" and d == "out" and t == "WBS":
                kind = "RESCHEDULE"
        if kind and t in IMPACT_TYPES:
            out.append((t, other["id"], rel, kind))
    return out


def analyse(db: Session, c: ChangeRequest, *, by: str) -> dict:
    if c.status not in ("SUBMITTED", "REVIEW"):
        raise SIError("제출·검토 상태에서 영향 분석을 할 수 있습니다.", 409)
    rows = {(i.target_type, i.target_id): i for i in db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id))}
    starts = [i for i in rows.values() if i.depth == 0 and i.status == "CONFIRMED"]
    if not starts:
        raise SIError("영향을 분석할 대상(관련 요구사항·WBS 등)을 먼저 지정하세요.", 409)
    found: dict[tuple[str, str], dict] = {}
    frontier = []
    for i in starts:
        o = trace.resolve(db, i.target_type, i.target_id)
        if o is not None and o.project_id == c.project_id:
            frontier.append((o, [{"type": o.type, "id": o.id, "label": o.label}]))
    seen = {(o.type, o.id) for o, _ in frontier}
    for depth in range(1, MAX_DEPTH + 1):
        nxt = []
        for o, path in frontier:
            for t, oid, rel, kind in _neighbours(db, c.project_id, o):
                if (t, oid) in seen:
                    continue
                seen.add((t, oid))
                other = trace.resolve(db, t, oid)
                if other is None:
                    continue
                p = [*path, {"type": t, "id": oid, "label": other.label, "relation": rel}]
                found[(t, oid)] = {"kind": kind, "depth": depth, "path": p}
                nxt.append((other, p))
        frontier = nxt
    added = updated = superseded = 0
    for key, f in found.items():
        row = rows.get(key)
        evidence = {"path": f["path"], "rule": "추적성 연결을 따라 찾음"}
        if row is None:
            db.add(ChangeImpact(change_request_id=c.id, target_type=key[0], target_id=key[1], impact_kind=f["kind"], origin="RULE", depth=f["depth"],
                                confidence=CONFIDENCE[f["depth"]], evidence=evidence, status="PROPOSED"))
            added += 1
        elif row.origin == "RULE" and row.status in ("PROPOSED", "SUPERSEDED"):
            row.impact_kind, row.depth, row.confidence, row.evidence, row.status = f["kind"], f["depth"], CONFIDENCE[f["depth"]], evidence, "PROPOSED"
            updated += 1
    for key, row in rows.items():
        if row.origin == "RULE" and row.status == "PROPOSED" and key not in found:
            row.status = "SUPERSEDED"  # the links that led there are gone
            superseded += 1
    c.analyzed_at = utcnow()
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="analysis", old=None,
                new=f"제안 {added}건 추가 · {updated}건 갱신 · {superseded}건 해당 없음", by=by, source="SYSTEM")
    db.commit()
    proposed = len(db.scalars(select(ChangeImpact.id).where(ChangeImpact.change_request_id == c.id, ChangeImpact.status == "PROPOSED")).all())
    return {"added": added, "updated": updated, "superseded": superseded, "proposed": proposed}


def get_impact(db: Session, impact_id: str) -> ChangeImpact:
    i = db.get(ChangeImpact, impact_id)
    if i is None:
        raise SIError("영향 항목을 찾을 수 없습니다.", 404)
    return i


def add_impact(db: Session, c: ChangeRequest, *, type_: str, oid: str, kind: str, description: str, by: str) -> ChangeImpact:
    if c.status not in OPEN:
        raise SIError("승인·기각·철회된 변경 요청은 고칠 수 없습니다.", 409)
    if kind not in IMPACT_KINDS:
        raise SIError(f"알 수 없는 영향 종류입니다: {kind}", 422)
    o = _target(db, c.project_id, type_, oid)
    row = db.scalar(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id, ChangeImpact.target_type == o.type, ChangeImpact.target_id == o.id))
    now = utcnow()
    if row is None:
        row = ChangeImpact(change_request_id=c.id, target_type=o.type, target_id=o.id, impact_kind=kind, description=description.strip(), origin="USER", depth=0,
                           status="CONFIRMED", confirmed_by=by, confirmed_at=now)
        db.add(row)
    else:
        row.impact_kind, row.description, row.status, row.confirmed_by, row.confirmed_at = kind, description.strip(), "CONFIRMED", by, now
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="impact", old=None, new=f"{o.label} ({IMPACT_LABEL[kind]})", by=by)
    db.commit()
    return row


def decide_impact(db: Session, c: ChangeRequest, i: ChangeImpact, *, status: str, kind: str | None, description: str | None, by: str) -> ChangeImpact:
    if c.status not in OPEN:
        raise SIError("승인·기각·철회된 변경 요청은 고칠 수 없습니다.", 409)
    if status not in ("CONFIRMED", "DISMISSED"):
        raise SIError("확정 또는 제외만 할 수 있습니다.", 422)
    if i.status == "SUPERSEDED":
        raise SIError("다시 분석했을 때 더 이상 찾지 못한 항목입니다.", 409)
    if kind is not None:
        if kind not in IMPACT_KINDS:
            raise SIError(f"알 수 없는 영향 종류입니다: {kind}", 422)
        i.impact_kind = kind
    if description is not None:
        i.description = description.strip()
    old = i.status
    i.status, i.confirmed_by, i.confirmed_at = status, by, utcnow()
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="impact_status", old=f"{i.target_type}:{i.target_id} {old}",
                new=f"{i.target_type}:{i.target_id} {status}", by=by)
    db.commit()
    return i


def impacts_out(db: Session, c: ChangeRequest) -> list[dict]:
    out = []
    for i in db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id).order_by(ChangeImpact.depth, ChangeImpact.created_at)):
        o = trace.resolve(db, i.target_type, i.target_id) if i.target_type in trace.RESOLVERS else None
        out.append({"id": i.id, "target_type": i.target_type, "type_label": trace.TYPE_LABEL.get(i.target_type, i.target_type), "target_id": i.target_id,
                    "label": o.label if o else "(삭제된 대상)", "exists": o is not None and o.project_id == c.project_id, "impact_kind": i.impact_kind,
                    "impact_label": IMPACT_LABEL[i.impact_kind], "description": i.description, "origin": i.origin, "depth": i.depth,
                    "confidence": i.confidence, "evidence": i.evidence, "status": i.status, "confirmed_by": i.confirmed_by,
                    "confirmed_at": i.confirmed_at.isoformat() if i.confirmed_at else None})
    return out


# ---- schedule what-if ---------------------------------------------------------------------------------


def schedule_effect(db: Session, c: ChangeRequest, today: date | None = None) -> dict:
    """If the estimated extra days were added to every CONFIRMED WBS impact: the project's expected end before / after."""
    rows = [i for i in db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id, ChangeImpact.target_type == "WBS",
                                                             ChangeImpact.status == "CONFIRMED"))]
    if not c.estimated_days:
        return {"available": False, "reason": "추가 작업 일수를 입력하면 일정 영향을 계산합니다."}
    plan = wbs.build(db, c.project_id, today)
    leaves = {i.target_id for i in rows if i.target_id in plan.nodes and not plan.nodes[i.target_id].summary}
    if not leaves:
        return {"available": False, "reason": "확정된 WBS 영향(하위 작업이 없는 작업)이 없어 일정 영향을 계산할 수 없습니다."}
    after = wbs.build(db, c.project_id, today, extra={i: c.estimated_days for i in leaves})

    def end(p: wbs.Plan) -> date | None:
        ends = [n.exp_end for n in p.nodes.values() if not n.summary and n.exp_end and n.item.status != "CANCELLED"]
        return max(ends) if ends else None

    b, a = end(plan), end(after)
    moved = [{"id": n.item.id, "title": n.item.title, "before": plan.nodes[n.item.id].exp_end.isoformat(), "after": n.exp_end.isoformat()}
             for n in after.nodes.values() if not n.summary and n.exp_end and plan.nodes[n.item.id].exp_end and n.exp_end != plan.nodes[n.item.id].exp_end]
    pe = plan.project.end_date
    return {"available": True, "estimated_days": c.estimated_days, "items": len(leaves), "expected_end_before": b.isoformat() if b else None,
            "expected_end_after": a.isoformat() if a else None, "shift_days": (a - b).days if a and b else None,
            "project_end": pe.isoformat() if pe else None, "slip_vs_project_end": (a - pe).days if a and pe and a > pe else 0, "moved": moved,
            "note": "확정된 WBS 영향 작업마다 추가 일수를 더하고 선후행을 따라 전파한 단순 계산입니다. 실제 일정은 WBS에서 조정한 뒤 기준 일정 변경으로 확정합니다."}


# ---- approval -----------------------------------------------------------------------------------------


def pending_approval(db: Session, c: ChangeRequest) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.kind == APPROVAL_KIND, ApprovalRequest.target_id == c.id, ApprovalRequest.status == "PENDING"))


def _confirmed(db: Session, c: ChangeRequest) -> list[ChangeImpact]:
    return list(db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id, ChangeImpact.status == "CONFIRMED")
                           .order_by(ChangeImpact.target_type, ChangeImpact.target_id)))


def _fingerprint(db: Session, req: ApprovalRequest) -> Any:
    c = db.get(ChangeRequest, req.target_id)
    if c is None or c.deleted_at:
        return None
    proposed = len(db.scalars(select(ChangeImpact.id).where(ChangeImpact.change_request_id == c.id, ChangeImpact.status == "PROPOSED")).all())
    # a re-analysis after the request that adds proposals must not slip through unreviewed
    return [c.status, {k: getattr(c, k) for k in CONTENT}, [(i.target_type, i.target_id, i.impact_kind) for i in _confirmed(db, c)], proposed]


def _apply(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415

    if edits:
        raise ApprovalError("변경 요청은 내용을 고쳐 승인할 수 없습니다. 거절한 뒤 고쳐서 다시 요청하세요.", 422)
    c = db.get(ChangeRequest, req.target_id)
    if c is None or c.deleted_at is not None or c.status != "REVIEW":
        raise ApprovalError("검토 상태의 변경 요청만 승인할 수 있습니다.", 409)
    by = req.decided_by or "unknown"
    links = 0
    for i in _confirmed(db, c):
        if i.target_type in ("REQUIREMENT", "WBS", "DELIVERABLE", "TEST_CASE", "DECISION") and trace.resolve(db, i.target_type, i.target_id):
            if trace.add_confirmed(db, c.project_id, source=(i.target_type, i.target_id), relation="CHANGED_BY", target=("CHANGE_REQUEST", c.id), by=by,
                                   note=f"{c.cr_code} 승인으로 확정"):
                links += 1
        if i.target_type == "REQUIREMENT" and i.impact_kind == "MODIFY":
            r = db.get(Requirement, i.target_id)
            if r is not None and r.deleted_at is None and r.status in reqs.APPROVED_LIKE:  # open the next version for the edit
                why = f"{c.cr_code} 승인: {c.title}"
                hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="current_version", old=r.current_version,
                            new=r.current_version + 1, by=by, source="CHANGE_REQUEST", evidence=why)
                hist.record(db, project_id=r.project_id, target_type="REQUIREMENT", target_id=r.id, field="status", old=r.status, new="REVIEW", by=by,
                            source="CHANGE_REQUEST", evidence=why)
                r.current_version += 1
                r.status, r.change_request_id = "REVIEW", c.id
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="status", old=c.status, new="APPROVED", by=by,
                source="APPROVAL", evidence=req.decision_note)
    c.status, c.decided_by, c.decided_at, c.decision_note = "APPROVED", by, utcnow(), req.decision_note


def register_approval() -> None:
    from app.core import approvals  # noqa: PLC0415

    approvals.register(APPROVAL_KIND, approvals.Handler(apply=_apply, fingerprint=_fingerprint, permission="cr.approve"))


def request_approval(db: Session, c: ChangeRequest, *, by: str) -> ApprovalRequest:
    from app.core import approvals  # noqa: PLC0415

    if c.status != "REVIEW":
        raise SIError("검토 상태에서 승인을 요청할 수 있습니다.", 409)
    if pending_approval(db, c):
        raise SIError("이미 승인을 기다리는 요청이 있습니다.", 409)
    open_ = db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id, ChangeImpact.status == "PROPOSED")).all()
    if open_:
        raise SIError(f"검토하지 않은 영향 제안이 {len(open_)}건 있습니다. 확정하거나 제외한 뒤 승인을 요청하세요.", 409)
    conf = _confirmed(db, c)
    req = approvals.create(db, APPROVAL_KIND, title=f"{c.cr_code} {c.title} 승인", proposed={"status": "APPROVED", "impacts": [
        {"type": i.target_type, "id": i.target_id, "kind": i.impact_kind} for i in conf]}, project_id=c.project_id, target_type="change_request",
        target_id=c.id, requested_by=by, evidence={"reason": c.reason, "estimated_days": c.estimated_days})
    c.approval_request_id = req.id
    db.commit()
    return req


# ---- read ---------------------------------------------------------------------------------------------


def out(c: ChangeRequest) -> dict:
    return {"id": c.id, "project_id": c.project_id, "cr_no": c.cr_no, "cr_code": c.cr_code, "title": c.title, "cr_type": c.cr_type,
            "type_label": TYPE_LABEL[c.cr_type], "reason": c.reason, "description": c.description, "before_text": c.before_text, "after_text": c.after_text,
            "requester_name": c.requester_name, "requested_at": c.requested_at.isoformat() if c.requested_at else None, "estimated_days": c.estimated_days,
            "status": c.status, "status_label": STATUS_LABEL[c.status], "decided_by": c.decided_by,
            "decided_at": c.decided_at.isoformat() if c.decided_at else None, "decision_note": c.decision_note, "source": c.source, "source_ref": c.source_ref,
            "analyzed_at": c.analyzed_at.isoformat() if c.analyzed_at else None, "created_by": c.created_by, "created_at": c.created_at.isoformat(),
            "updated_at": c.updated_at.isoformat()}


def list_for(db: Session, project_ids: list[str] | None, *, status: str | None = None, q: str | None = None) -> list[dict]:
    stmt = select(ChangeRequest).where(ChangeRequest.deleted_at.is_(None))
    if project_ids is not None:
        stmt = stmt.where(ChangeRequest.project_id.in_(project_ids))
    if status:
        stmt = stmt.where(ChangeRequest.status == status)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(ChangeRequest.title.ilike(pat), ChangeRequest.description.ilike(pat), ChangeRequest.cr_code.ilike(pat)))
    rows = list(db.scalars(stmt.order_by(ChangeRequest.project_id, ChangeRequest.cr_no.desc())))
    counts: dict[str, dict[str, int]] = {}
    if rows:
        for cid, st in db.execute(select(ChangeImpact.change_request_id, ChangeImpact.status).where(ChangeImpact.change_request_id.in_([r.id for r in rows]))):
            counts.setdefault(cid, {}).setdefault(st, 0)
            counts[cid][st] += 1
    return [out(r) | {"impacts": counts.get(r.id, {})} for r in rows]


def follow_ups(db: Session, c: ChangeRequest) -> list[dict]:
    """After approval: what the PM still has to do by hand (re-plan WBS, edit the reopened requirements)."""
    if c.status not in ("APPROVED", "IMPLEMENTED"):
        return []
    out = []
    for i in _confirmed(db, c):
        o = trace.resolve(db, i.target_type, i.target_id)
        if o is None:
            continue
        if i.target_type == "WBS":
            out.append({"type": "WBS", "id": o.id, "label": o.label, "todo": "WBS 일정을 조정하고 기준 일정 변경을 요청하세요."})
        elif i.target_type == "REQUIREMENT":
            r = db.get(Requirement, o.id)
            if r and r.change_request_id == c.id:
                out.append({"type": "REQUIREMENT", "id": o.id, "label": o.label, "todo": f"v{r.current_version} 내용을 고친 뒤 다시 승인을 받으세요."})
        elif i.impact_kind == "RETEST":
            out.append({"type": i.target_type, "id": o.id, "label": o.label, "todo": "다시 테스트하세요."})
    return out
