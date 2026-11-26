"""Project memory proposals and approval (PHASE 8-5, STEP 11–13).

Proposals are derived from the meeting's *current* minutes every time they are asked
for, so they follow the user's edits and never go stale. Nothing reaches the project
until the user accepts it; accepted items are stored as CONFIRMED (optionally with the
user's wording), rejected ones as REJECTED so they are not proposed again.

Kinds: DECISION → project_decisions · ISSUE → project_issues · SUMMARY → project_memory

PHASE 8-6 change proposals (from the verified continuity analysis) touch EARLIER records:
TASK_STATUS (an earlier task's status) · DECISION_CHANGE (an earlier confirmed decision) ·
ISSUE_STATUS (an earlier confirmed issue). PI-4 adds TASK_ASSIGNEE / TASK_DUE from the rule checks
(app.intelligence.rules): their answers live on the continuity finding (APPLIED / REJECTED), not in
minutes.continuity. The target is re-checked at approval time: it
must belong to an earlier meeting of the same project. Answers are kept in
minutes.continuity["answers"]; an accepted change also records a meeting relation.
"""

from __future__ import annotations

import hashlib
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.review_agent import NEEDS_REVIEW, norm
from datetime import date

from app.models import ActionItem, ContinuityFinding, Meeting, MeetingMinutes, MeetingRelation, ProjectDecision, ProjectIssue, ProjectMemory, utcnow
from app.services import task as task_service
from app.schemas.project import MemoryApplyIn, MemoryProposal, MemoryProposalsOut, MemoryRecord, SimilarRecord


class MemoryServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _key(kind: str, content: str) -> str:
    return hashlib.sha1(f"{kind}|{norm(content)}".encode()).hexdigest()[:20]


def _records(db: Session, meeting: Meeting) -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    out += [("DECISION", r) for r in db.scalars(select(ProjectDecision).where(ProjectDecision.meeting_id == meeting.id, ProjectDecision.project_id == meeting.project_id))]
    out += [("ISSUE", r) for r in db.scalars(select(ProjectIssue).where(ProjectIssue.meeting_id == meeting.id, ProjectIssue.project_id == meeting.project_id))]
    out += [("SUMMARY", r) for r in db.scalars(select(ProjectMemory).where(ProjectMemory.source_meeting_id == meeting.id, ProjectMemory.project_id == meeting.project_id))]
    return out


def _content(kind: str, r) -> str:
    return r.decision_content if kind == "DECISION" else r.issue_title if kind == "ISSUE" else r.memory_content


def _similar_confirmed(db: Session, meeting: Meeting, kind: str, content: str) -> list[SimilarRecord]:
    """Already-confirmed records in this project that say the same thing (rule 5) — including ones this
    meeting already produced, e.g. the new decision of an approved decision change."""
    if kind == "SUMMARY":
        return []
    model, col, text = (ProjectDecision, ProjectDecision.meeting_id, ProjectDecision.decision_content) if kind == "DECISION" else (ProjectIssue, ProjectIssue.meeting_id, ProjectIssue.issue_title)
    rows = db.execute(
        select(model.id, text, Meeting.id, Meeting.title, Meeting.meeting_date)
        .join(Meeting, Meeting.id == col)
        .where(model.project_id == meeting.project_id, model.review_status == "CONFIRMED", *([model.status == "ACTIVE"] if kind == "DECISION" else []))
    ).all()
    from app.agents.continuity_agent import _same_task  # noqa: PLC0415 - shared "same thing?" test (wording or content words)

    c = norm(content)
    return [
        SimilarRecord(record_id=rid, content=t, meeting_id=mid, meeting_title=title, meeting_date=d)
        for rid, t, mid, title, d in rows
        if c and (c in norm(t) or norm(t) in c or SequenceMatcher(None, c, norm(t)).ratio() >= 0.8 or _same_task(content, t))
    ]


def _require_project(meeting: Meeting) -> None:
    if not meeting.project_id:
        raise MemoryServiceError("프로젝트에 연결된 회의만 프로젝트 메모리에 반영할 수 있습니다.", 409)


TASK_STATUS_LABEL = {"PENDING": "대기", "IN_PROGRESS": "진행 중", "DONE": "완료", "COMPLETED": "완료", "DELAYED": "지연", "ON_HOLD": "보류",
                     "CANCELLED": "취소", "UNKNOWN": "확인 필요"}
DECISION_STATUS = {"CHANGED": "CHANGED", "CANCELLED": "CANCELLED", "ON_HOLD": "ON_HOLD"}
ISSUE_STATUS = {"RESOLVED": "RESOLVED", "IN_PROGRESS": "IN_PROGRESS"}


def _earlier_same_project(db: Session, meeting: Meeting, other_id: str | None) -> Meeting | None:
    """The other meeting, if it is an EARLIER meeting of the SAME project (rule 7)."""
    other = db.get(Meeting, other_id) if other_id else None
    if other is None or other.id == meeting.id or other.project_id != meeting.project_id:
        return None
    if (other.meeting_date, other.created_at) > (meeting.meeting_date, meeting.created_at):
        return None
    return other


def _target(other: Meeting, record_id: str, content: str) -> SimilarRecord:
    return SimilarRecord(record_id=record_id, content=content, meeting_id=other.id, meeting_title=other.title, meeting_date=other.meeting_date)


def _change_proposals(db: Session, meeting: Meeting, cont: dict) -> list[MemoryProposal]:
    answers = cont.get("answers") or {}
    out: list[MemoryProposal] = []
    for bucket in ("completed_items", "ongoing_items", "delayed_items", "stopped_items"):
        for it in cont.get(bucket) or []:
            row = db.get(ActionItem, it.get("source_record_id") or "")
            other = _earlier_same_project(db, meeting, row.meeting_id if row else None)
            if row is None or other is None or row.status == it["status"]:
                continue
            k = _key("TASK_STATUS", f"{row.id}|{it['status']}")
            if k in answers:
                continue
            out.append(MemoryProposal(
                key=k, kind="TASK_STATUS", content=f"{row.task}: {TASK_STATUS_LABEL.get(row.status, row.status)} → {TASK_STATUS_LABEL.get(it['status'], it['status'])}",
                evidence=it.get("evidence", ""), timestamp=it.get("timestamp", "미확인"), target=_target(other, row.id, row.task),
                before=row.status, after=it["status"], editable=False,
            ))
    for it in cont.get("changed_decisions") or []:
        if it.get("source_type") != "PROJECT_DECISION":
            continue  # minutes-only decisions are shown in the analysis; there is no project record to change
        row = db.get(ProjectDecision, it.get("source_record_id") or "")
        other = _earlier_same_project(db, meeting, row.meeting_id if row else None)
        if row is None or other is None or row.review_status != "CONFIRMED" or row.status != "ACTIVE":
            continue
        k = _key("DECISION_CHANGE", f"{row.id}|{it['change']}|{it.get('after', '')}")
        if k in answers:
            continue
        out.append(MemoryProposal(
            key=k, kind="DECISION_CHANGE", content=it["after"] if it["change"] == "CHANGED" else row.decision_content,
            evidence=it.get("evidence", ""), timestamp=it.get("timestamp", "미확인"), target=_target(other, row.id, row.decision_content),
            before=row.decision_content, after=it["after"] if it["change"] == "CHANGED" else f"({it['change']})", editable=it["change"] == "CHANGED",
        ))
    for it in cont.get("resolved_issues", []) + [x for x in cont.get("unresolved_issues", []) if x.get("status") == "IN_PROGRESS"]:
        if it.get("source_type") != "PROJECT_ISSUE":
            continue
        row = db.get(ProjectIssue, it.get("source_record_id") or "")
        other = _earlier_same_project(db, meeting, row.meeting_id if row else None)
        if row is None or other is None or row.review_status != "CONFIRMED" or row.status == it["status"]:
            continue
        k = _key("ISSUE_STATUS", f"{row.id}|{it['status']}")
        if k in answers:
            continue
        out.append(MemoryProposal(
            key=k, kind="ISSUE_STATUS", content=f"{row.issue_title}: {row.status} → {it['status']}", evidence=it.get("evidence", ""),
            timestamp=it.get("timestamp", "미확인"), target=_target(other, row.id, row.issue_title), before=row.status, after=it["status"], editable=False,
        ))
    return out


RULE_KINDS = ("TASK_ASSIGNEE", "TASK_DUE")


def _rule_findings(db: Session, meeting: Meeting) -> list[ContinuityFinding]:
    return list(db.scalars(select(ContinuityFinding).where(
        ContinuityFinding.meeting_id == meeting.id, ContinuityFinding.origin == "RULE", ContinuityFinding.active.is_(True),
        ContinuityFinding.review_status == "PROPOSED", ContinuityFinding.proposal_key.is_not(None), ContinuityFinding.target_type == "TASK",
        ContinuityFinding.finding_type == "CHANGED", ContinuityFinding.aspect.in_(("ASSIGNEE", "SCHEDULE"))).order_by(ContinuityFinding.created_at)))


def _rule_proposals(db: Session, meeting: Meeting) -> list[MemoryProposal]:
    """PI-4: assignee / deadline-date changes the rule checks found → proposals on the EARLIER task."""
    from app.intelligence import tracking  # noqa: PLC0415

    out: list[MemoryProposal] = []
    for f in _rule_findings(db, meeting):
        row = db.get(ActionItem, f.target_ref or "")
        other = _earlier_same_project(db, meeting, row.meeting_id if row else None)
        if row is None or other is None or not task_service.is_open(row.status):
            continue
        cur = next((a for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting.id)) if f.subject == a.task), None)
        common = dict(key=f.proposal_key, evidence=f.evidence or "", timestamp=f.timestamp or "미확인", target=_target(other, row.id, row.task))
        if f.aspect == "ASSIGNEE":
            new = (cur.assignee if cur else f.after) or ""
            if not new or new.strip() == (row.assignee or "").strip():
                continue
            out.append(MemoryProposal(kind="TASK_ASSIGNEE", content=new, before=row.assignee, after=new, editable=True, **common))
        else:
            due = tracking.proposed_due(cur.deadline if cur else "", meeting.meeting_date)
            if due is None or row.due_date == due:
                continue
            out.append(MemoryProposal(kind="TASK_DUE", content=due.isoformat(), before=row.due_date.isoformat() if row.due_date else None,
                                      after=due.isoformat(), editable=True, **common))
    return out


def _apply_rule_change(db: Session, meeting: Meeting, p: MemoryProposal, accepted: bool, content: str | None, *, by: str) -> None:
    """Changes the EARLIER task's assignee / due date — only here, only after approval. The answer is kept on the finding."""
    assert p.target is not None
    f = db.scalar(select(ContinuityFinding).where(ContinuityFinding.meeting_id == meeting.id, ContinuityFinding.proposal_key == p.key,
                                                  ContinuityFinding.origin == "RULE"))
    if accepted:
        row = db.get(ActionItem, p.target.record_id)
        if row is None or _earlier_same_project(db, meeting, row.meeting_id) is None:
            raise MemoryServiceError("대상 업무를 찾을 수 없거나 이 프로젝트의 이전 회의 업무가 아닙니다.", 409)
        value = (content or "").strip() or p.content
        evidence = f"{meeting.meeting_date.isoformat()} 「{meeting.title}」 {p.timestamp} \"{p.evidence}\""
        if p.kind == "TASK_ASSIGNEE":
            if len(value) > 200:
                raise MemoryServiceError("담당자 이름이 너무 깁니다.", 422)
            task_service.apply_changes(db, row, {"assignee": value}, by=by, source="APPROVAL", evidence=evidence)
            _relate(db, meeting, row.meeting_id, "PROGRESS_UPDATE", f"업무 '{row.task}' 담당자 {p.before} → {value}")
        else:
            try:
                due = date.fromisoformat(value)
            except ValueError as exc:
                raise MemoryServiceError("마감일은 YYYY-MM-DD 형식이어야 합니다.", 422) from exc
            task_service.apply_changes(db, row, {"due_date": due}, by=by, source="APPROVAL", evidence=evidence)
            _relate(db, meeting, row.meeting_id, "PROGRESS_UPDATE", f"업무 '{row.task}' 마감일 {p.before or '없음'} → {due.isoformat()}")
    if f is not None:
        f.review_status, f.updated_at = ("APPLIED" if accepted else "REJECTED"), utcnow()


def _relate(db: Session, meeting: Meeting, other_id: str, relation_type: str, description: str) -> None:
    exists = db.scalar(select(MeetingRelation.id).where(
        MeetingRelation.source_meeting_id == other_id, MeetingRelation.target_meeting_id == meeting.id, MeetingRelation.relation_type == relation_type))
    if not exists:
        db.add(MeetingRelation(project_id=meeting.project_id, source_meeting_id=other_id, target_meeting_id=meeting.id, relation_type=relation_type,
                               description=description[:1000]))
        db.flush()  # visible to the next check in the same approval (sessions do not autoflush)


def proposals(db: Session, meeting: Meeting) -> MemoryProposalsOut:
    _require_project(meeting)
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting.id))
    records = _records(db, meeting)
    answered = {r.proposal_key for _, r in records if r.proposal_key}
    items: list[MemoryProposal] = []
    if mn is not None:
        candidates: list[tuple[str, str, str, str]] = []  # kind, content, evidence, timestamp
        candidates += [("DECISION", d["content"], d.get("evidence", ""), d.get("timestamp", "미확인")) for d in mn.decisions or [] if d.get("content")]
        # "[검증 필요]" items were not grounded in this meeting: never proposed as project facts
        candidates += [("ISSUE", t, "", "미확인") for t in mn.open_issues or [] if t and not t.startswith(NEEDS_REVIEW)]
        if mn.meeting_summary.strip():
            candidates.append(("SUMMARY", mn.meeting_summary.strip(), "", "미확인"))
        seen: set[str] = set()
        items += _change_proposals(db, meeting, mn.continuity or {})
        items += _rule_proposals(db, meeting)
        for kind, content, evidence, ts in candidates:
            k = _key(kind, content)
            if k in answered or k in seen:
                continue
            seen.add(k)
            items.append(MemoryProposal(key=k, kind=kind, content=content, evidence=evidence, timestamp=ts, similar_confirmed=_similar_confirmed(db, meeting, kind, content)))
    confirmed = [
        MemoryRecord(id=r.id, kind=kind, content=_content(kind, r), review_status=r.review_status, created_at=r.created_at)
        for kind, r in records
        if r.review_status == "CONFIRMED"
    ]
    return MemoryProposalsOut(meeting_id=meeting.id, project_id=meeting.project_id, has_minutes=mn is not None, proposals=items, confirmed=confirmed)


def apply(db: Session, meeting: Meeting, body: MemoryApplyIn, *, by: str = "user") -> MemoryProposalsOut:
    """Accept (optionally edited) or reject proposals by key. Unknown keys = stale screen → 409."""
    _require_project(meeting)
    current = {p.key: p for p in proposals(db, meeting).proposals}
    missing = [i.key for i in body.items if i.key not in current]
    if missing:
        raise MemoryServiceError("회의록이 바뀌어 제안 목록이 달라졌습니다. 새로 고친 뒤 다시 선택하세요.", 409)
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting.id))
    for item in body.items:
        p = current[item.key]
        accepted = item.action == "accept"
        if p.kind in RULE_KINDS:
            _apply_rule_change(db, meeting, p, accepted, item.content, by=by)
            continue
        if p.kind in ("TASK_STATUS", "DECISION_CHANGE", "ISSUE_STATUS"):
            _apply_change(db, meeting, mn, p, accepted, item.content, by=by)
            continue
        status = "CONFIRMED" if accepted else "REJECTED"
        content = (item.content or "").strip() if accepted and item.content and item.content.strip() else p.content
        common = {"project_id": meeting.project_id, "review_status": status, "proposal_key": p.key}
        if p.kind == "DECISION":
            db.add(ProjectDecision(**common, meeting_id=meeting.id, decision_content=content, decision_date=meeting.meeting_date, status="ACTIVE",
                                   source_timestamp=p.timestamp, evidence=p.evidence))
        elif p.kind == "ISSUE":
            db.add(ProjectIssue(**common, meeting_id=meeting.id, issue_title=content[:500], issue_description=content if len(content) > 500 else "", status="OPEN"))
        else:
            db.add(ProjectMemory(**common, source_meeting_id=meeting.id, memory_type="SUMMARY", memory_content=content, importance=3))
    db.commit()
    _sync_findings(db, meeting)
    return proposals(db, meeting)


def _sync_findings(db: Session, meeting: Meeting) -> None:
    from app.intelligence import findings  # noqa: PLC0415 - keeps approval states of the normalised rows current

    findings.sync_safely(db, meeting)


def _apply_change(db: Session, meeting: Meeting, mn: MeetingMinutes, p: MemoryProposal, accepted: bool, content: str | None, *, by: str = "user") -> None:
    """Changes an EARLIER record — only here, only after the user approved it."""
    assert p.target is not None
    if accepted:
        if p.kind == "TASK_STATUS":
            row = db.get(ActionItem, p.target.record_id)
            if row is None or _earlier_same_project(db, meeting, row.meeting_id) is None:
                raise MemoryServiceError("대상 업무를 찾을 수 없거나 이 프로젝트의 이전 회의 업무가 아닙니다.", 409)
            task_service.apply_changes(db, row, {"status": p.after}, by=by, source="APPROVAL",
                                       evidence=f"{meeting.meeting_date.isoformat()} 「{meeting.title}」 {p.timestamp} \"{p.evidence}\"")
            _relate(db, meeting, row.meeting_id, "PROGRESS_UPDATE", f"업무 '{row.task}' 상태 {p.before} → {p.after}")
        elif p.kind == "DECISION_CHANGE":
            row = db.get(ProjectDecision, p.target.record_id)
            if row is None or row.meeting_id is None or _earlier_same_project(db, meeting, row.meeting_id) is None:
                raise MemoryServiceError("대상 결정을 찾을 수 없거나 이 프로젝트의 이전 회의 결정이 아닙니다.", 409)
            change = "CHANGED" if p.editable else (p.after or "").strip("()")
            row.status = DECISION_STATUS.get(change, "CHANGED")
            if change == "CHANGED":
                new = (content or "").strip() or p.content
                db.add(ProjectDecision(project_id=meeting.project_id, meeting_id=meeting.id, decision_content=new, decision_date=meeting.meeting_date,
                                       status="ACTIVE", source_timestamp=p.timestamp, evidence=p.evidence, previous_decision_id=row.id,
                                       review_status="CONFIRMED", proposal_key=p.key))
            _relate(db, meeting, row.meeting_id, "RELATED_DECISION", f"결정 '{row.decision_content}' → {change}")
        else:
            row = db.get(ProjectIssue, p.target.record_id)
            if row is None or row.meeting_id is None or _earlier_same_project(db, meeting, row.meeting_id) is None:
                raise MemoryServiceError("대상 이슈를 찾을 수 없거나 이 프로젝트의 이전 회의 이슈가 아닙니다.", 409)
            row.status = ISSUE_STATUS.get(p.after or "", row.status)
            _relate(db, meeting, row.meeting_id, "SAME_ISSUE", f"이슈 '{row.issue_title}' → {row.status}")
    cont = dict(mn.continuity or {})
    cont["answers"] = {**(cont.get("answers") or {}), p.key: "accepted" if accepted else "rejected"}
    mn.continuity = cont  # reassign so the JSON column is saved


def revoke(db: Session, meeting: Meeting, record_id: str) -> MemoryProposalsOut:
    """Undo an approval: the confirmed record of THIS meeting is removed and becomes a proposal again."""
    _require_project(meeting)
    for _kind, r in _records(db, meeting):
        if r.id == record_id and r.review_status == "CONFIRMED":
            prev_id = getattr(r, "previous_decision_id", None)
            if prev_id:  # undoing an approved decision change: the earlier decision is active again
                prev = db.get(ProjectDecision, prev_id)
                if prev is not None:
                    prev.status = "ACTIVE"
                mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting.id))
                if mn is not None and mn.continuity and r.proposal_key:
                    cont = dict(mn.continuity)
                    cont["answers"] = {k: v for k, v in (cont.get("answers") or {}).items() if k != r.proposal_key}
                    mn.continuity = cont
            db.delete(r)
            db.commit()
            _sync_findings(db, meeting)
            return proposals(db, meeting)
    raise MemoryServiceError("이 회의에서 확정한 프로젝트 기록을 찾을 수 없습니다.", 404)
