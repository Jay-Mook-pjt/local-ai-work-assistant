"""PI-4: action tracking — one piece of work across meetings.

    chain_ids     every task of the same work (linked by related_action_item_id, any direction, same project)
    timeline      the chain, where it was talked about (task_mentions), its change history, its findings
    repeat_marks  "talked about unfinished in N meetings" for tasks of a list (from PI-3 RULE findings)
    proposed_due  the date a spoken deadline names, for an approval proposal (year from the meeting date;
                  shown to the user to confirm or correct — never written without approval)
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ActionItem, ActionItemHistory, ContinuityFinding, Meeting, TaskMention
from app.services.chat.verify import dates_in


class TrackingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def chain_ids(db: Session, task: ActionItem) -> set[str]:
    """Tasks linked to this one directly or through others. Links never cross projects."""
    seen = {task.id}
    frontier = {task.id}
    while frontier:
        rows = db.execute(select(ActionItem.id, ActionItem.related_action_item_id).where(
            or_(ActionItem.id.in_(frontier), ActionItem.related_action_item_id.in_(frontier)))).all()
        nxt: set[str] = set()
        for tid, rel in rows:
            for x in (tid, rel):
                if x and x not in seen:
                    nxt.add(x)
        # a linked id may point at a task of another project: keep only this project's
        if nxt:
            ok = set(db.scalars(select(ActionItem.id).where(ActionItem.id.in_(nxt), ActionItem.project_id == task.project_id)))
            nxt &= ok
        seen |= nxt
        frontier = nxt
    return seen


def timeline(db: Session, task_id: str) -> dict:
    task = db.get(ActionItem, task_id)
    if task is None:
        raise TrackingError("업무를 찾을 수 없습니다.", 404)
    ids = chain_ids(db, task)
    rows = db.execute(select(ActionItem, Meeting).join(Meeting, Meeting.id == ActionItem.meeting_id).where(ActionItem.id.in_(ids))
                      .order_by(Meeting.meeting_date, Meeting.created_at, ActionItem.position)).all()
    chain = [{"id": a.id, "task": a.task, "assignee": a.assignee, "deadline": a.deadline, "due_date": a.due_date, "status": a.status,
              "meeting_id": m.id, "meeting_title": m.title, "meeting_date": m.meeting_date, "timestamp": a.timestamp, "current": a.id == task.id}
             for a, m in rows]
    titles = {m.id: m.title for _a, m in rows}
    mentions = []
    for mt in db.scalars(select(TaskMention).where(TaskMention.action_item_id.in_(ids)).order_by(TaskMention.meeting_date, TaskMention.created_at)):
        if mt.meeting_id not in titles:
            m = db.get(Meeting, mt.meeting_id)
            titles[mt.meeting_id] = m.title if m else ""
        mentions.append({"meeting_id": mt.meeting_id, "meeting_title": titles[mt.meeting_id], "meeting_date": mt.meeting_date, "kind": mt.kind,
                         "status_text": mt.status_text, "evidence": mt.evidence, "timestamp": mt.timestamp, "action_item_id": mt.action_item_id})
    history = [{"action_item_id": h.action_item_id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value, "changed_by": h.changed_by,
                "source": h.source, "evidence": h.evidence, "created_at": h.created_at}
               for h in db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id.in_(ids)).order_by(ActionItemHistory.created_at))]
    findings = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.target_type == "TASK", ContinuityFinding.target_ref.in_(ids),
                                                               ContinuityFinding.active.is_(True)).order_by(ContinuityFinding.created_at)))
    unfinished = sorted({x["meeting_id"] for x in mentions if x["kind"] != "COMPLETED"} | {c["meeting_id"] for c in chain})
    completed = any(x["kind"] == "COMPLETED" for x in mentions) or any(c["status"] in ("DONE", "COMPLETED") for c in chain)
    return {"task_id": task.id, "chain": chain, "mentions": mentions, "history": history, "findings": findings,
            "meetings_mentioned": len(unfinished), "completed": completed}


def repeat_marks(db: Session, tasks: list[ActionItem]) -> dict[str, int]:
    """Task id → N for 'unfinished in N meetings' (the latest active RULE finding of its chain)."""
    if not tasks:
        return {}
    projects = {t.project_id for t in tasks if t.project_id}
    if not projects:
        return {}
    marks: dict[str, int] = {}
    rows = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.project_id.in_(projects), ContinuityFinding.origin == "RULE",
                                                           ContinuityFinding.finding_type == "DELAYED", ContinuityFinding.aspect == "MENTION",
                                                           ContinuityFinding.active.is_(True)).order_by(ContinuityFinding.created_at.desc())))
    wanted = {t.id for t in tasks}
    for f in rows:
        root = db.get(ActionItem, f.target_ref or "")
        m = re.match(r"(\d+)회", f.after or "")
        if root is None or not m:
            continue
        n = int(m.group(1))
        for tid in chain_ids(db, root) & wanted:
            marks[tid] = max(marks.get(tid, 0), n)
    return marks


def proposed_due(spoken: str, meeting_date: date) -> date | None:
    """The single absolute date in the spoken deadline. Year: as written, else the meeting's year
    (the next year when that would put it more than ~6 months before the meeting). None if 0 or 2+ dates."""
    found = dates_in(spoken or "")
    if len({(m, d) for _y, m, d in found}) != 1:
        return None
    y, m, d = next(iter(found))
    try:
        if y:
            return date(y, m, d)
        cand = date(meeting_date.year, m, d)
        if (meeting_date - cand).days > 183:
            cand = date(meeting_date.year + 1, m, d)
        return cand
    except ValueError:
        return None
