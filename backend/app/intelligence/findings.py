"""Continuity results (meeting_minutes.continuity, PHASE 8) → `continuity_findings` + `task_mentions`.

The PHASE 8 analysis stays as it is; this module only normalises what it stored:

    completed_items                       → COMPLETED   (TASK, STATUS)
    ongoing_items                         → CONTINUED   (TASK, STATUS)
    delayed_items                         → DELAYED     (TASK, STATUS)
    stopped_items (CANCELLED / ON_HOLD)   → CHANGED     (TASK, STATUS)
    unconfirmed_items                     → NEEDS_CONFIRMATION (TASK)
    carried_over_items                    → CONTINUED   (TASK, MENTION — the same work assigned again)
    new_items                             → NEW         (TASK)
    reaffirmed_decisions                  → CONTINUED   (DECISION)
    changed_decisions (CHANGED/CANCELLED/ON_HOLD) → CHANGED (DECISION, CONTENT)
    resolved_issues                       → COMPLETED   (ISSUE)
    unresolved_issues IN_PROGRESS/UNRESOLVED → CONTINUED; UNCONFIRMED → NEEDS_CONFIRMATION

`map_continuity` is pure (also used by the data migration). `sync_meeting` writes rows idempotently:
the same judgement updates its row; a judgement no longer present is marked active=False (never deleted).
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionItem, ContinuityFinding, Meeting, MeetingMinutes, TaskMention, utcnow

STATUS_KO = {"PENDING": "대기", "IN_PROGRESS": "진행 중", "DONE": "완료", "COMPLETED": "완료", "DELAYED": "지연", "ON_HOLD": "보류",
             "CANCELLED": "취소", "UNKNOWN": "확인 필요", "RESOLVED": "해결", "UNRESOLVED": "미해결", "UNCONFIRMED": "확인 필요"}

# bucket → (finding_type, aspect, target_type) ; decisions / issues / stopped are resolved per item below
_TASK_BUCKETS = {
    "completed_items": ("COMPLETED", "STATUS"),
    "ongoing_items": ("CONTINUED", "STATUS"),
    "delayed_items": ("DELAYED", "STATUS"),
    "stopped_items": ("CHANGED", "STATUS"),
    "unconfirmed_items": ("NEEDS_CONFIRMATION", "STATUS"),
    "carried_over_items": ("CONTINUED", "MENTION"),
}


def _proposal_key(kind: str, content: str) -> str:
    from app.services.memory_service import _key  # noqa: PLC0415 - same key as the approval proposals

    return _key(kind, content)


def _fkey(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:40]


def map_continuity(cont: dict | None, *, meeting_id: str, project_id: str | None) -> list[dict]:
    """Rows for `continuity_findings` (without ids). Pure: no DB access."""
    if not cont:
        return []
    answers = cont.get("answers") or {}
    rows: list[dict] = []

    def add(bucket: str, ftype: str, aspect: str, target: str, it: dict, *, subject: str, before: str | None, after: str | None,
            pkey: str | None = None, note: str | None = None) -> None:
        ref = it.get("source_record_id")
        review = "INFO"
        if pkey:
            review = {"accepted": "APPLIED", "rejected": "REJECTED"}.get(answers.get(pkey, ""), "PROPOSED")
        rows.append({
            "project_id": project_id, "meeting_id": meeting_id, "finding_key": _fkey(bucket, target, ref or subject, aspect),
            "finding_type": ftype, "aspect": aspect, "target_type": target, "target_ref": ref, "ref_meeting_id": it.get("meeting_id"),
            "subject": subject, "before": before, "after": after, "evidence": it.get("evidence") or None,
            "timestamp": it.get("timestamp") if it.get("timestamp") not in (None, "", "미확인") else None,
            "proposal_key": pkey, "review_status": review, "note": note or it.get("note") or None,
        })

    for bucket, (ftype, aspect) in _TASK_BUCKETS.items():
        for it in cont.get(bucket) or []:
            status = it.get("status")
            prev = it.get("previous_status")
            pkey = None
            if bucket in ("completed_items", "ongoing_items", "delayed_items", "stopped_items") and it.get("source_record_id") and status:
                pkey = _proposal_key("TASK_STATUS", f"{it['source_record_id']}|{status}")
            if bucket == "carried_over_items":
                add(bucket, ftype, aspect, "TASK", it, subject=it.get("text") or it.get("task") or "", before=it.get("text"), after=it.get("task"),
                    note=f"이번 회의에서 다시 배정됨 (담당 {it.get('assignee') or '미확인'}, 기한 {it.get('deadline') or '미확인'})")
            else:
                add(bucket, ftype, aspect, "TASK", it, subject=it.get("text") or "", before=STATUS_KO.get(prev, prev) if prev else None,
                    after=STATUS_KO.get(status, status) if status else None, pkey=pkey)
    for it in cont.get("new_items") or []:
        rows.append({
            "project_id": project_id, "meeting_id": meeting_id, "finding_key": _fkey("new_items", "TASK", it.get("task"), "STATUS"),
            "finding_type": "NEW", "aspect": "STATUS", "target_type": "TASK", "target_ref": None, "ref_meeting_id": None, "subject": it.get("task") or "",
            "before": None, "after": f"담당 {it.get('assignee') or '미확인'} · 기한 {it.get('deadline') or '미확인'}", "evidence": None,
            "timestamp": it.get("timestamp") if it.get("timestamp") not in (None, "", "미확인") else None, "proposal_key": None, "review_status": "INFO",
            "note": None,
        })
    for it in cont.get("reaffirmed_decisions") or []:
        add("reaffirmed_decisions", "CONTINUED", "CONTENT", "DECISION", it, subject=it.get("before") or "", before=it.get("before"), after=it.get("after"))
    for it in cont.get("changed_decisions") or []:
        change = it.get("change") or "CHANGED"
        pkey = None
        if it.get("source_type") == "PROJECT_DECISION" and it.get("source_record_id"):
            pkey = _proposal_key("DECISION_CHANGE", f"{it['source_record_id']}|{change}|{it.get('after', '')}")
        after = it.get("after") if change == "CHANGED" else {"CANCELLED": "(취소)", "ON_HOLD": "(보류)"}.get(change, change)
        add("changed_decisions", "CHANGED", "CONTENT", "DECISION", it, subject=it.get("before") or "", before=it.get("before"), after=after, pkey=pkey)
    for bucket in ("resolved_issues", "unresolved_issues"):
        for it in cont.get(bucket) or []:
            status = it.get("status") or ""
            ftype = "COMPLETED" if bucket == "resolved_issues" else ("NEEDS_CONFIRMATION" if status == "UNCONFIRMED" else "CONTINUED")
            pkey = None
            if it.get("source_type") == "PROJECT_ISSUE" and it.get("source_record_id") and status in ("RESOLVED", "IN_PROGRESS"):
                pkey = _proposal_key("ISSUE_STATUS", f"{it['source_record_id']}|{status}")
            add(bucket, ftype, "STATUS", "ISSUE", it, subject=it.get("text") or "", before=None, after=STATUS_KO.get(status, status), pkey=pkey)
    return rows


_MENTION_KIND = {"COMPLETED": "COMPLETED", "DELAYED": "DELAYED", "CHANGED": "CHANGED", "NEEDS_CONFIRMATION": "NEEDS_CONFIRMATION", "CONTINUED": "CONTINUED"}


def sync_meeting(db: Session, meeting: Meeting) -> int:
    """Brings this meeting's findings and task mentions in line with its stored continuity. Returns active rows."""
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting.id))
    rows = map_continuity(mn.continuity if mn else None, meeting_id=meeting.id, project_id=meeting.project_id)
    refs = {r["ref_meeting_id"] for r in rows if r["ref_meeting_id"]}
    alive = set(db.scalars(select(Meeting.id).where(Meeting.id.in_(refs)))) if refs else set()
    for r in rows:  # the earlier meeting may have been deleted since the analysis
        if r["ref_meeting_id"] not in alive:
            r["ref_meeting_id"] = None
    existing = {f.finding_key: f for f in db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == meeting.id,
                                                                                      ContinuityFinding.origin != "RULE"))}  # RULE rows: rules.py
    now = utcnow()
    keep = set()
    for r in rows:
        keep.add(r["finding_key"])
        f = existing.get(r["finding_key"])
        if f is None:
            db.add(ContinuityFinding(**r, origin="ANALYSIS", active=True, created_at=now, updated_at=now))
        else:
            for k, v in r.items():
                setattr(f, k, v)
            f.active, f.updated_at = True, now
    for k, f in existing.items():
        if k not in keep and f.active:
            f.active, f.updated_at = False, now

    # task mentions: this meeting's own tasks (RAISED; plus the earlier task they continue) and earlier tasks it talked about
    have = {(m.action_item_id, m.kind) for m in db.scalars(select(TaskMention).where(TaskMention.meeting_id == meeting.id))}

    def mention(task_id: str | None, kind: str, status_text: str | None, evidence: str | None, ts: str | None) -> None:
        if not task_id or (task_id, kind) in have or db.get(ActionItem, task_id) is None:
            return
        have.add((task_id, kind))
        db.add(TaskMention(action_item_id=task_id, project_id=meeting.project_id, meeting_id=meeting.id, kind=kind, status_text=status_text,
                           evidence=evidence, timestamp=ts, meeting_date=meeting.meeting_date))

    for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting.id)):
        mention(a.id, "RAISED", STATUS_KO.get(a.status, a.status), a.evidence or None, a.timestamp if a.timestamp != "미확인" else None)
        if a.related_action_item_id:
            mention(a.related_action_item_id, "CONTINUED", "다시 배정", a.evidence or None, a.timestamp if a.timestamp != "미확인" else None)
    for r in rows:
        if r["target_type"] == "TASK" and r["target_ref"] and r["finding_type"] in _MENTION_KIND:
            mention(r["target_ref"], _MENTION_KIND[r["finding_type"]], r["after"], r["evidence"], r["timestamp"])
    db.commit()
    return len(rows)


def sync_safely(db: Session, meeting: Meeting) -> None:
    """For call sites inside existing flows: a problem here must never break minutes or approvals."""
    import logging  # noqa: PLC0415

    try:
        sync_meeting(db, meeting)
    except Exception:  # noqa: BLE001
        db.rollback()
        logging.getLogger(__name__).exception("Continuity findings sync failed for meeting %s", meeting.id)
    try:
        from app.intelligence import rules  # noqa: PLC0415

        rules.sync_from(db, meeting)  # PI-3 rule checks for this meeting and the later ones
    except Exception:  # noqa: BLE001
        db.rollback()
        logging.getLogger(__name__).exception("Continuity rule checks failed for meeting %s", meeting.id)
    from app.intelligence import decisions  # noqa: PLC0415

    decisions.rebuild_safely(db, meeting.project_id)  # PI-5 decision threads (handles its own errors)
    from app.services import semantic  # noqa: PLC0415

    semantic.enqueue_safely(db, meeting.project_id)  # PI-6 vectors for the new meeting's search units
