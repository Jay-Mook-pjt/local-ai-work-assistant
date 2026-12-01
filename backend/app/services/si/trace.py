"""Traceability links (SI-C base; the graph/matrix engine comes in SI-G). Design: docs/SI-B-design.md §5.

* Stored links (traceability_links) are validated before they are written: the type/relation pair is
  allowed, both objects exist, BOTH belong to the link's project, no self link, no duplicate, no
  DEPENDS_ON cycle. AI/rule links are PROPOSED until a user confirms them.
* Links that existing columns already express (a task's meeting, an earlier task, a decision's previous
  decision, task mentions, meeting relations …) are NOT copied: `links_of` derives them on read
  (origin SYSTEM, read-only), so there is one source of truth.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    ActionItem, ChangeRequest, Defect, Deliverable, KnowledgeDocument, Meeting, MeetingRelation, ProjectDecision, ProjectIssue, Requirement, TaskMention, TestCase, TestResult,
    TestRun, TraceabilityLink, WbsDependency, WbsItem, utcnow,
)
from app.services.si import SIError

OBJECT_TYPES = ("REQUIREMENT", "CHANGE_REQUEST", "WBS", "TASK", "MEETING", "DECISION", "ISSUE", "DELIVERABLE", "TEST_CASE", "TEST_RESULT", "DEFECT", "DOCUMENT")
RELATIONS = ("DERIVED_FROM", "IMPLEMENTS", "VALIDATES", "DEPENDS_ON", "RELATED_TO", "CHANGED_BY", "DISCUSSED_IN", "APPROVED_BY", "EVIDENCED_BY")
TYPE_LABEL = {"REQUIREMENT": "요구사항", "CHANGE_REQUEST": "변경 요청", "WBS": "WBS", "TASK": "업무", "MEETING": "회의", "DECISION": "결정사항",
              "ISSUE": "이슈", "DELIVERABLE": "산출물", "TEST_CASE": "테스트 케이스", "TEST_RESULT": "테스트 결과", "DEFECT": "결함",
              "DOCUMENT": "문서"}  # DOCUMENT: a knowledge document of the project (role-based workspace PHASE 5)
RELATION_LABEL = {"DERIVED_FROM": "도출", "IMPLEMENTS": "구현", "VALIDATES": "검증", "DEPENDS_ON": "의존", "RELATED_TO": "관련",
                  "CHANGED_BY": "변경", "DISCUSSED_IN": "논의", "APPROVED_BY": "승인", "EVIDENCED_BY": "근거"}

_ANY = frozenset(OBJECT_TYPES)
_S = frozenset
# relation → [(allowed source types, allowed target types)] — design §5-3
RULES: dict[str, list[tuple[frozenset[str], frozenset[str]]]] = {
    "DERIVED_FROM": [(_S({"REQUIREMENT"}), _S({"MEETING", "DECISION", "DELIVERABLE", "CHANGE_REQUEST", "REQUIREMENT"})),
                     (_S({"TASK", "ISSUE", "DECISION"}), _S({"MEETING"})), (_S({"DEFECT"}), _S({"TEST_RESULT"}))],
    "IMPLEMENTS": [(_S({"WBS", "TASK", "DELIVERABLE"}), _S({"REQUIREMENT"})), (_S({"TASK"}), _S({"WBS"}))],
    "VALIDATES": [(_S({"TEST_CASE"}), _S({"REQUIREMENT"})), (_S({"TEST_RESULT"}), _S({"TEST_CASE"}))],
    "DEPENDS_ON": [(_S({"REQUIREMENT"}), _S({"REQUIREMENT"})), (_S({"WBS"}), _S({"WBS"})), (_S({"DELIVERABLE"}), _S({"DELIVERABLE"}))],
    "CHANGED_BY": [(_S({"REQUIREMENT", "WBS", "DELIVERABLE", "TEST_CASE", "DECISION"}), _S({"CHANGE_REQUEST"}))],
    "DISCUSSED_IN": [(_ANY - {"MEETING"}, _S({"MEETING"}))],
    "APPROVED_BY": [(_S({"REQUIREMENT", "CHANGE_REQUEST", "DELIVERABLE"}), _S({"DECISION", "MEETING"}))],
    "EVIDENCED_BY": [(_ANY, _S({"DELIVERABLE", "MEETING", "TEST_RESULT", "DOCUMENT"}))],
    "RELATED_TO": [(_ANY, _ANY)],
}


def allowed(source_type: str, relation: str, target_type: str) -> bool:
    return any(source_type in s and target_type in t for s, t in RULES.get(relation, []))


# ---- object registry: how to find an object, its project and a short label -----------------------------


@dataclass(frozen=True)
class Obj:
    type: str
    id: str
    project_id: str | None
    label: str
    date: str | None = None


def _clip(s: str | None, n: int = 80) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _meeting(db: Session, oid: str) -> Obj | None:
    m = db.get(Meeting, oid)
    return Obj("MEETING", m.id, m.project_id, _clip(m.title), m.meeting_date.isoformat() if m.meeting_date else None) if m else None


def _task(db: Session, oid: str) -> Obj | None:
    a = db.get(ActionItem, oid)
    if a is None:
        return None
    m = db.get(Meeting, a.meeting_id)
    return Obj("TASK", a.id, m.project_id if m else None, _clip(a.task), m.meeting_date.isoformat() if m and m.meeting_date else None)


def _decision(db: Session, oid: str) -> Obj | None:
    d = db.get(ProjectDecision, oid)
    return Obj("DECISION", d.id, d.project_id, _clip(d.decision_content), d.decision_date.isoformat() if d.decision_date else None) if d else None


def _issue(db: Session, oid: str) -> Obj | None:
    i = db.get(ProjectIssue, oid)
    return Obj("ISSUE", i.id, i.project_id, _clip(i.issue_title)) if i else None


def _wbs(db: Session, oid: str) -> Obj | None:
    w = db.get(WbsItem, oid)
    if w is None or w.deleted_at is not None:
        return None
    return Obj("WBS", w.id, w.project_id, _clip(w.title), w.planned_end.isoformat() if w.planned_end else None)


def _requirement(db: Session, oid: str) -> Obj | None:
    r = db.get(Requirement, oid)
    return Obj("REQUIREMENT", r.id, r.project_id, _clip(f"{r.req_code} {r.title}")) if r is not None and r.deleted_at is None else None


def _change_request(db: Session, oid: str) -> Obj | None:
    c = db.get(ChangeRequest, oid)
    return Obj("CHANGE_REQUEST", c.id, c.project_id, _clip(f"{c.cr_code} {c.title}")) if c is not None and c.deleted_at is None else None


def _deliverable(db: Session, oid: str) -> Obj | None:
    d = db.get(Deliverable, oid)
    return Obj("DELIVERABLE", d.id, d.project_id, _clip(d.title), d.due_date.isoformat() if d.due_date else None) if d is not None and d.deleted_at is None else None


def _test_case(db: Session, oid: str) -> Obj | None:
    c = db.get(TestCase, oid)
    return Obj("TEST_CASE", c.id, c.project_id, _clip(f"{c.tc_code} {c.title}")) if c is not None and c.deleted_at is None else None


_RESULT_LABEL = {"PASS": "통과", "FAIL": "실패", "BLOCKED": "차단", "NOT_RUN": "미실행"}


def _test_result(db: Session, oid: str) -> Obj | None:
    r = db.get(TestResult, oid)
    if r is None or r.executed_at is None:  # a plan row (never executed) is not an object of its own
        return None
    run, c = db.get(TestRun, r.test_run_id), db.get(TestCase, r.test_case_id)
    if run is None or run.deleted_at is not None or c is None:
        return None
    return Obj("TEST_RESULT", r.id, r.project_id, _clip(f"{c.tc_code} · {run.name} {r.attempt}회차 {_RESULT_LABEL[r.result]}"), r.executed_at.astimezone().date().isoformat())


def _defect(db: Session, oid: str) -> Obj | None:
    d = db.get(Defect, oid)
    return Obj("DEFECT", d.id, d.project_id, _clip(f"{d.df_code} {d.title}")) if d is not None and d.deleted_at is None else None


def _document(db: Session, oid: str) -> Obj | None:
    """A knowledge document. One without a project (its project was deleted) belongs to no project and cannot be linked."""
    d = db.get(KnowledgeDocument, oid)
    return Obj("DOCUMENT", d.id, d.project_id, _clip(d.title), d.uploaded_at.astimezone().date().isoformat() if d.uploaded_at else None) if d else None


RESOLVERS: dict[str, Callable[[Session, str], Obj | None]] = {"MEETING": _meeting, "TASK": _task, "DECISION": _decision, "ISSUE": _issue, "WBS": _wbs,
                                                              "REQUIREMENT": _requirement, "CHANGE_REQUEST": _change_request,
                                                              "DELIVERABLE": _deliverable, "TEST_CASE": _test_case, "TEST_RESULT": _test_result,
                                                              "DEFECT": _defect, "DOCUMENT": _document}
# Kept in the objects themselves (action_items.wbs_item_id, wbs_dependencies, test_results.test_case_id, defects.found_in_result_id):
# shown as derived links, never stored twice.
MANAGED_ELSEWHERE = {("TASK", "IMPLEMENTS", "WBS"): "회의 업무와 WBS 작업의 연결은 WBS 화면에서 관리합니다.",
                     ("WBS", "DEPENDS_ON", "WBS"): "WBS 작업 사이의 선후행은 WBS 화면에서 관리합니다.",
                     ("TEST_RESULT", "VALIDATES", "TEST_CASE"): "테스트 결과와 케이스의 연결은 테스트 차수에서 결과를 기록할 때 생깁니다.",
                     ("DEFECT", "DERIVED_FROM", "TEST_RESULT"): "결함을 발견한 테스트 결과는 결함 등록 때 지정합니다."}


def register_type(type_: str, resolver: Callable[[Session, str], Obj | None]) -> None:
    assert type_ in OBJECT_TYPES, type_
    RESOLVERS[type_] = resolver


def resolve(db: Session, type_: str, oid: str) -> Obj | None:
    r = RESOLVERS.get(type_)
    return r(db, oid) if r else None


def _obj_out(o: Obj) -> dict:
    return {"type": o.type, "id": o.id, "label": o.label, "date": o.date, "type_label": TYPE_LABEL[o.type]}


# ---- derived (SYSTEM) links from existing columns ---------------------------------------------------


def _derived(db: Session, o: Obj) -> list[tuple[str, str, str, str, str]]:
    """(source_type, source_id, relation, target_type, target_id) already expressed by existing columns."""
    out: list[tuple[str, str, str, str, str]] = []
    if o.type == "WBS":
        for d in db.scalars(select(WbsDependency).where(WbsDependency.deleted_at.is_(None), or_(WbsDependency.predecessor_id == o.id, WbsDependency.successor_id == o.id))):
            out.append(("WBS", d.successor_id, "DEPENDS_ON", "WBS", d.predecessor_id))
        for tid in db.scalars(select(ActionItem.id).where(ActionItem.wbs_item_id == o.id)):
            out.append(("TASK", tid, "IMPLEMENTS", "WBS", o.id))
    if o.type == "TASK":
        a = db.get(ActionItem, o.id)
        out.append(("TASK", a.id, "DERIVED_FROM", "MEETING", a.meeting_id))
        if a.wbs_item_id:
            out.append(("TASK", a.id, "IMPLEMENTS", "WBS", a.wbs_item_id))
        if a.related_action_item_id:
            out.append(("TASK", a.id, "RELATED_TO", "TASK", a.related_action_item_id))
        for rid in db.scalars(select(ActionItem.id).where(ActionItem.related_action_item_id == a.id)):
            out.append(("TASK", rid, "RELATED_TO", "TASK", a.id))
        for mid in db.scalars(select(TaskMention.meeting_id).where(TaskMention.action_item_id == a.id, TaskMention.meeting_id != a.meeting_id).distinct()):
            out.append(("TASK", a.id, "DISCUSSED_IN", "MEETING", mid))
    elif o.type == "DECISION":
        d = db.get(ProjectDecision, o.id)
        if d.meeting_id:
            out.append(("DECISION", d.id, "DERIVED_FROM", "MEETING", d.meeting_id))
        if d.previous_decision_id:
            out.append(("DECISION", d.id, "RELATED_TO", "DECISION", d.previous_decision_id))
        for nid in db.scalars(select(ProjectDecision.id).where(ProjectDecision.previous_decision_id == d.id)):
            out.append(("DECISION", nid, "RELATED_TO", "DECISION", d.id))
    elif o.type == "ISSUE":
        i = db.get(ProjectIssue, o.id)
        if i.meeting_id:
            out.append(("ISSUE", i.id, "DERIVED_FROM", "MEETING", i.meeting_id))
        if i.related_issue_id:
            out.append(("ISSUE", i.id, "RELATED_TO", "ISSUE", i.related_issue_id))
        for nid in db.scalars(select(ProjectIssue.id).where(ProjectIssue.related_issue_id == i.id)):
            out.append(("ISSUE", nid, "RELATED_TO", "ISSUE", i.id))
    elif o.type == "TEST_CASE":
        for rid in db.scalars(select(TestResult.id).where(TestResult.test_case_id == o.id, TestResult.executed_at.is_not(None))):
            out.append(("TEST_RESULT", rid, "VALIDATES", "TEST_CASE", o.id))
    elif o.type == "TEST_RESULT":
        r = db.get(TestResult, o.id)
        out.append(("TEST_RESULT", r.id, "VALIDATES", "TEST_CASE", r.test_case_id))
        for did in db.scalars(select(Defect.id).where(Defect.found_in_result_id == r.id)):
            out.append(("DEFECT", did, "DERIVED_FROM", "TEST_RESULT", r.id))
    elif o.type == "DEFECT":
        d = db.get(Defect, o.id)
        if d.found_in_result_id:
            out.append(("DEFECT", d.id, "DERIVED_FROM", "TEST_RESULT", d.found_in_result_id))
    elif o.type == "MEETING":
        for tid in db.scalars(select(ActionItem.id).where(ActionItem.meeting_id == o.id)):
            out.append(("TASK", tid, "DERIVED_FROM", "MEETING", o.id))
        for did in db.scalars(select(ProjectDecision.id).where(ProjectDecision.meeting_id == o.id)):
            out.append(("DECISION", did, "DERIVED_FROM", "MEETING", o.id))
        for iid in db.scalars(select(ProjectIssue.id).where(ProjectIssue.meeting_id == o.id)):
            out.append(("ISSUE", iid, "DERIVED_FROM", "MEETING", o.id))
        rows = db.execute(select(TaskMention.action_item_id, ActionItem.meeting_id).join(ActionItem, ActionItem.id == TaskMention.action_item_id)
                          .where(TaskMention.meeting_id == o.id)).all()
        for tid in sorted({t for t, own in rows if own != o.id}):
            out.append(("TASK", tid, "DISCUSSED_IN", "MEETING", o.id))
        for r in db.scalars(select(MeetingRelation).where(or_(MeetingRelation.source_meeting_id == o.id, MeetingRelation.target_meeting_id == o.id))):
            out.append(("MEETING", r.source_meeting_id, "RELATED_TO", "MEETING", r.target_meeting_id))
    seen, uniq = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def derived_exists(db: Session, src: Obj, relation: str, tgt: Obj) -> bool:
    for s_t, s_id, rel, t_t, t_id in _derived(db, src):
        if rel != relation:
            continue
        if (s_t, s_id, t_t, t_id) == (src.type, src.id, tgt.type, tgt.id):
            return True
        if relation == "RELATED_TO" and (s_t, s_id, t_t, t_id) == (tgt.type, tgt.id, src.type, src.id):
            return True
    return False


# ---- create / delete / decide ------------------------------------------------------------------------


def _canonical(src: Obj, relation: str, tgt: Obj) -> tuple[Obj, Obj]:
    if relation == "RELATED_TO" and (tgt.type, tgt.id) < (src.type, src.id):
        return tgt, src
    return src, tgt


def _active(q):
    return q.where(TraceabilityLink.deleted_at.is_(None), TraceabilityLink.approval_status != "REJECTED")


def _reaches(db: Session, project_id: str, start: tuple[str, str], goal: tuple[str, str]) -> bool:
    """Is `goal` reachable from `start` along active DEPENDS_ON links (source → target)?"""
    edges: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for link in db.scalars(_active(select(TraceabilityLink).where(TraceabilityLink.project_id == project_id, TraceabilityLink.relation_type == "DEPENDS_ON"))):
        edges.setdefault((link.source_type, link.source_id), []).append((link.target_type, link.target_id))
    stack, seen = [start], {start}
    while stack:
        n = stack.pop()
        if n == goal:
            return True
        for m in edges.get(n, []):
            if m not in seen:
                seen.add(m)
                stack.append(m)
    return False


def validate(db: Session, project_id: str, source_type: str, source_id: str, relation: str, target_type: str, target_id: str) -> tuple[Obj, Obj]:
    """Every check of design §5-4 except the user's permission (checked by the caller). Raises SIError."""
    for t in (source_type, target_type):
        if t not in OBJECT_TYPES:
            raise SIError(f"알 수 없는 객체 유형입니다: {t}", 422)
        if t not in RESOLVERS:
            raise SIError(f"아직 연결할 수 없는 유형입니다: {TYPE_LABEL[t]}", 422)
    if relation not in RELATIONS:
        raise SIError(f"알 수 없는 관계입니다: {relation}", 422)
    if (source_type, relation, target_type) in MANAGED_ELSEWHERE:
        raise SIError(MANAGED_ELSEWHERE[(source_type, relation, target_type)], 422)
    if not allowed(source_type, relation, target_type):
        raise SIError(f"{TYPE_LABEL[source_type]} → {TYPE_LABEL[target_type]} 사이에는 '{RELATION_LABEL[relation]}' 관계를 만들 수 없습니다.", 422)
    if (source_type, source_id) == (target_type, target_id):
        raise SIError("같은 대상끼리는 연결할 수 없습니다.", 422)
    src, tgt = resolve(db, source_type, source_id), resolve(db, target_type, target_id)
    if src is None or tgt is None:
        raise SIError("연결할 대상을 찾을 수 없습니다.", 404)
    if src.project_id != project_id or tgt.project_id != project_id:
        raise SIError("같은 프로젝트에 속한 대상끼리만 연결할 수 있습니다.", 422)
    if derived_exists(db, src, relation, tgt):
        raise SIError("이미 기존 기록(회의·업무 연결)으로 연결돼 있습니다.", 409)
    if relation == "DEPENDS_ON" and _reaches(db, project_id, (tgt.type, tgt.id), (src.type, src.id)):
        raise SIError("이 의존 관계를 추가하면 순환이 생깁니다.", 422)
    return src, tgt


def create_link(db: Session, project_id: str, *, source_type: str, source_id: str, relation: str, target_type: str, target_id: str, by: str,
                origin: str = "USER", confidence: float | None = None, evidence: dict | None = None, note: str | None = None) -> TraceabilityLink:
    if origin not in ("USER", "AI", "RULE"):
        raise SIError(f"알 수 없는 출처입니다: {origin}", 422)
    src, tgt = validate(db, project_id, source_type, source_id, relation, target_type, target_id)
    src, tgt = _canonical(src, relation, tgt)
    status = "CONFIRMED" if origin == "USER" else "PROPOSED"
    existing = db.scalar(select(TraceabilityLink).where(
        TraceabilityLink.project_id == project_id, TraceabilityLink.source_type == src.type, TraceabilityLink.source_id == src.id,
        TraceabilityLink.target_type == tgt.type, TraceabilityLink.target_id == tgt.id, TraceabilityLink.relation_type == relation))
    if existing is not None:
        if existing.deleted_at is None and existing.approval_status != "REJECTED":
            raise SIError("이미 같은 연결이 있습니다.", 409)
        if existing.approval_status == "REJECTED" and origin != "USER":
            raise SIError("사용자가 거절한 연결은 다시 제안하지 않습니다.", 409)
        # revive the row (keeps the unique key and its history)
        existing.deleted_at, existing.approval_status, existing.origin = None, status, origin
        existing.created_by, existing.created_at = by, utcnow()
        existing.confidence = confidence if origin != "USER" else None
        existing.evidence_reference, existing.note, existing.decided_by, existing.decided_at = evidence, note, None, None
        db.commit()
        return existing
    link = TraceabilityLink(project_id=project_id, source_type=src.type, source_id=src.id, target_type=tgt.type, target_id=tgt.id,
                            relation_type=relation, created_by=by, origin=origin, approval_status=status,
                            confidence=confidence if origin != "USER" else None, evidence_reference=evidence, note=note)
    db.add(link)
    db.commit()
    return link


def get_link(db: Session, link_id: str) -> TraceabilityLink:
    link = db.get(TraceabilityLink, link_id)
    if link is None or link.deleted_at is not None:
        raise SIError("연결을 찾을 수 없습니다.", 404)
    return link


def delete_link(db: Session, link: TraceabilityLink, *, note: str | None = None) -> None:
    """Soft delete (the row stays for the history)."""
    link.deleted_at = utcnow()
    if note:
        link.note = note
    db.commit()


def decide(db: Session, link: TraceabilityLink, *, approve: bool, by: str) -> TraceabilityLink:
    if link.approval_status != "PROPOSED":
        raise SIError("제안 상태인 연결만 확정하거나 거절할 수 있습니다.", 409)
    if approve:  # the objects may have changed since the proposal
        src, tgt = resolve(db, link.source_type, link.source_id), resolve(db, link.target_type, link.target_id)
        if src is None or tgt is None or src.project_id != link.project_id or tgt.project_id != link.project_id:
            raise SIError("연결 대상이 삭제됐거나 다른 프로젝트로 옮겨져 확정할 수 없습니다.", 409)
    link.approval_status = "CONFIRMED" if approve else "REJECTED"
    link.decided_by, link.decided_at = by, utcnow()
    db.commit()
    return link


# ---- read ---------------------------------------------------------------------------------------------


def _item(db: Session, me: Obj, s_t: str, s_id: str, rel: str, t_t: str, t_id: str, project_id: str, link: TraceabilityLink | None) -> dict | None:
    outgoing = (s_t, s_id) == (me.type, me.id)
    o_t, o_id = (t_t, t_id) if outgoing else (s_t, s_id)
    other = resolve(db, o_t, o_id) if o_t in RESOLVERS else None
    if other is None or other.project_id != project_id:
        return None  # dangling or now in another project: hidden here, reported by integrity()
    base: dict[str, Any] = {"relation": rel, "relation_label": RELATION_LABEL[rel], "direction": "out" if outgoing or rel == "RELATED_TO" else "in",
                            "other": _obj_out(other)}
    if link is None:
        return base | {"id": None, "origin": "SYSTEM", "approval_status": "CONFIRMED", "editable": False, "created_by": None, "created_at": None,
                       "confidence": None, "evidence_reference": None, "note": None}
    return base | {"id": link.id, "origin": link.origin, "approval_status": link.approval_status, "editable": True, "created_by": link.created_by,
                   "created_at": link.created_at.isoformat(), "confidence": link.confidence, "evidence_reference": link.evidence_reference,
                   "note": link.note}


def links_of(db: Session, project_id: str, type_: str, oid: str, *, include_proposed: bool = True) -> dict:
    me = resolve(db, type_, oid) if type_ in RESOLVERS else None
    if me is None or me.project_id != project_id:
        raise SIError("대상을 찾을 수 없습니다.", 404)
    q = _active(select(TraceabilityLink).where(TraceabilityLink.project_id == project_id, or_(
        (TraceabilityLink.source_type == type_) & (TraceabilityLink.source_id == oid),
        (TraceabilityLink.target_type == type_) & (TraceabilityLink.target_id == oid))))
    if not include_proposed:
        q = q.where(TraceabilityLink.approval_status == "CONFIRMED")
    items = []
    for link in db.scalars(q.order_by(TraceabilityLink.created_at)):
        if (it := _item(db, me, link.source_type, link.source_id, link.relation_type, link.target_type, link.target_id, project_id, link)):
            items.append(it)
    for s_t, s_id, rel, t_t, t_id in _derived(db, me):
        if (it := _item(db, me, s_t, s_id, rel, t_t, t_id, project_id, None)):
            items.append(it)
    return {"object": _obj_out(me), "links": items, "confirmed": sum(1 for i in items if i["approval_status"] == "CONFIRMED"),
            "proposed": sum(1 for i in items if i["approval_status"] == "PROPOSED")}


def list_links(db: Session, project_id: str, *, status: str | None = None, limit: int = 500) -> list[TraceabilityLink]:
    q = select(TraceabilityLink).where(TraceabilityLink.project_id == project_id, TraceabilityLink.deleted_at.is_(None))
    if status:
        q = q.where(TraceabilityLink.approval_status == status)
    return list(db.scalars(q.order_by(TraceabilityLink.created_at.desc()).limit(limit)))


def integrity(db: Session, project_id: str) -> dict:
    """Stored links whose object is gone or now belongs to another project. Reports only, changes nothing."""
    problems = []
    rows = list_links(db, project_id, limit=100000)
    for link in rows:
        for side, t, i in (("source", link.source_type, link.source_id), ("target", link.target_type, link.target_id)):
            o = resolve(db, t, i) if t in RESOLVERS else None
            if o is None:
                problems.append({"link_id": link.id, "side": side, "type": t, "id": i, "problem": "MISSING", "label": "대상이 없습니다"})
            elif o.project_id != project_id:
                problems.append({"link_id": link.id, "side": side, "type": t, "id": i, "problem": "OTHER_PROJECT", "label": "다른 프로젝트로 옮겨졌습니다"})
    return {"checked": len(rows), "problems": problems}


def retire_for_meeting(db: Session, meeting_id: str, by: str) -> int:
    """Before a meeting is deleted: soft-delete stored links to it and to the records deleted with it
    (its tasks, decisions and issues). The caller commits together with the deletion."""
    targets = [("MEETING", meeting_id)]
    targets += [("TASK", i) for i in db.scalars(select(ActionItem.id).where(ActionItem.meeting_id == meeting_id))]
    targets += [("DECISION", i) for i in db.scalars(select(ProjectDecision.id).where(ProjectDecision.meeting_id == meeting_id))]
    targets += [("ISSUE", i) for i in db.scalars(select(ProjectIssue.id).where(ProjectIssue.meeting_id == meeting_id))]
    n, now = 0, utcnow()
    for t, i in targets:
        for link in db.scalars(select(TraceabilityLink).where(TraceabilityLink.deleted_at.is_(None), or_(
                (TraceabilityLink.source_type == t) & (TraceabilityLink.source_id == i), (TraceabilityLink.target_type == t) & (TraceabilityLink.target_id == i)))):
            link.deleted_at, link.note = now, f"회의 삭제로 정리됨 ({by})"
            n += 1
    return n


def link_out(link: TraceabilityLink) -> dict:
    return {"id": link.id, "project_id": link.project_id, "source_type": link.source_type, "source_id": link.source_id, "target_type": link.target_type,
            "target_id": link.target_id, "relation_type": link.relation_type, "created_at": link.created_at.isoformat(), "created_by": link.created_by,
            "evidence_reference": link.evidence_reference, "confidence": link.confidence, "approval_status": link.approval_status, "origin": link.origin,
            "note": link.note, "decided_by": link.decided_by, "decided_at": link.decided_at.isoformat() if link.decided_at else None}


def add_confirmed(db: Session, project_id: str, *, source: tuple[str, str], relation: str, target: tuple[str, str], by: str, note: str | None = None) -> bool:
    """For flows that already have the user's decision (an approved change request): validates and adds a
    CONFIRMED link WITHOUT committing (the caller's transaction). False when it exists already / is derived."""
    try:
        src, tgt = validate(db, project_id, source[0], source[1], relation, target[0], target[1])
    except SIError as exc:
        if exc.status_code == 409:
            return False
        raise
    src, tgt = _canonical(src, relation, tgt)
    row = db.scalar(select(TraceabilityLink).where(
        TraceabilityLink.project_id == project_id, TraceabilityLink.source_type == src.type, TraceabilityLink.source_id == src.id,
        TraceabilityLink.target_type == tgt.type, TraceabilityLink.target_id == tgt.id, TraceabilityLink.relation_type == relation))
    if row is not None and row.deleted_at is None and row.approval_status != "REJECTED":
        if row.approval_status == "PROPOSED":
            row.approval_status, row.decided_by, row.decided_at = "CONFIRMED", by, utcnow()
            return True
        return False
    if row is None:
        db.add(TraceabilityLink(project_id=project_id, source_type=src.type, source_id=src.id, target_type=tgt.type, target_id=tgt.id,
                                relation_type=relation, created_by=by, origin="USER", approval_status="CONFIRMED", note=note))
    else:
        row.deleted_at, row.approval_status, row.origin, row.created_by, row.created_at, row.note = None, "CONFIRMED", "USER", by, utcnow(), note
    return True


def objects(db: Session, project_id: str, type_: str, q: str | None = None, limit: int = 200) -> list[dict]:
    """Objects of one type in the project, for choosing a link target."""
    rows: list[Obj] = []
    if type_ == "MEETING":
        rows = [_meeting(db, i) for i in db.scalars(select(Meeting.id).where(Meeting.project_id == project_id).order_by(Meeting.meeting_date.desc()))]
    elif type_ == "TASK":
        mids = select(Meeting.id).where(Meeting.project_id == project_id)
        rows = [_task(db, i) for i in db.scalars(select(ActionItem.id).where(ActionItem.meeting_id.in_(mids)))]
    elif type_ == "DECISION":
        rows = [_decision(db, i) for i in db.scalars(select(ProjectDecision.id).where(ProjectDecision.project_id == project_id))]
    elif type_ == "ISSUE":
        rows = [_issue(db, i) for i in db.scalars(select(ProjectIssue.id).where(ProjectIssue.project_id == project_id))]
    elif type_ == "WBS":
        rows = [_wbs(db, i) for i in db.scalars(select(WbsItem.id).where(WbsItem.project_id == project_id, WbsItem.deleted_at.is_(None)).order_by(WbsItem.seq))]
    elif type_ == "REQUIREMENT":
        rows = [_requirement(db, i) for i in db.scalars(select(Requirement.id).where(Requirement.project_id == project_id, Requirement.deleted_at.is_(None))
                                                       .order_by(Requirement.req_no))]
    elif type_ == "CHANGE_REQUEST":
        rows = [_change_request(db, i) for i in db.scalars(select(ChangeRequest.id).where(ChangeRequest.project_id == project_id, ChangeRequest.deleted_at.is_(None))
                                                          .order_by(ChangeRequest.cr_no))]
    elif type_ == "DELIVERABLE":
        rows = [_deliverable(db, i) for i in db.scalars(select(Deliverable.id).where(Deliverable.project_id == project_id, Deliverable.deleted_at.is_(None))
                                                       .order_by(Deliverable.created_at))]
    elif type_ == "DOCUMENT":
        rows = [_document(db, i) for i in db.scalars(select(KnowledgeDocument.id).where(KnowledgeDocument.project_id == project_id)
                                                    .order_by(KnowledgeDocument.uploaded_at.desc()))]
    else:
        raise SIError(f"아직 연결할 수 없는 유형입니다: {TYPE_LABEL.get(type_, type_)}", 422)
    out = [_obj_out(o) for o in rows if o is not None]
    if q and q.strip():
        out = [o for o in out if q.strip().lower() in o["label"].lower()]
    return out[:limit]
