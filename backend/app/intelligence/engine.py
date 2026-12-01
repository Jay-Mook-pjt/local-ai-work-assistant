"""Project Intelligence entry point.

`snapshot(db, project_id)` = the project's records normalised once, with ids for every source
(meeting / task / decision / issue / document / finding). Later steps (briefing, risk, dashboard) read
this instead of re-querying and re-ranking everything. It is cached in `intel_cache` and rebuilt only
when the project's data fingerprint changes (fingerprint.py).

Search stays where it is (history_search for meetings, knowledge.search for documents); `search`
here only calls both for one project, so callers do not mix up project scopes.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.intelligence.fingerprint import project_fingerprint
from app.models import ActionItemHistory, ContinuityFinding, IntelCache, KnowledgeDocument, Meeting, MeetingMinutes, Project, TaskMention, utcnow
from app.services.task import CLOSED, queries

log = logging.getLogger(__name__)
SNAPSHOT_VERSION = 1  # bump when the snapshot's shape changes (old cache entries are then ignored)


class IntelError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


# ---- one builder at a time (SI-M) -------------------------------------------------------------------------------
# Several people opening the same project's intelligence page, or the worker re-deriving decision threads after a
# meeting while someone looks at the page, used to rebuild the same derived rows at the same time: the second insert
# of a cache row failed (UNIQUE intel_cache, HTTP 500, seen in the 2026-11-26 log and the SI-M load test) and two
# rebuilds could both add the same decision threads / risk signals. Rebuilds of one project's derived data now take a
# lock named after what they rebuild:
#   PostgreSQL: pg_advisory_xact_lock in the caller's own transaction (API and worker processes alike; released at
#               commit; PostgreSQL's deadlock detection sees it together with the row locks)
#   SQLite:     an in-process lock (SQLite already lets one writer at a time; the worker is a separate process, so
#               the cache write below also tolerates a row another process inserted first)
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_key(name: str) -> int:
    return int.from_bytes(hashlib.sha256(f"lawa:{name}".encode()).digest()[:8], "big", signed=True)


@contextmanager
def project_lock(db: Session, project_id: str, name: str) -> Iterator[None]:
    """Serialises rebuilding `name` (snapshot, decision_threads, risks, …) of one project. Re-entrant."""
    key = f"{project_id}:{name}"
    db.flush()  # autoflush is off: the re-reads below (populate_existing) must not overwrite this session's own changes
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _lock_key(key)})
        yield
        return
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        yield


def _current(db: Session, project_id: str, kind: str) -> IntelCache | None:
    # populate_existing: what another request committed while this one waited for the lock (expire_on_commit is off)
    return db.scalar(select(IntelCache).where(IntelCache.project_id == project_id, IntelCache.kind == kind).execution_options(populate_existing=True))


def store(db: Session, project_id: str, kind: str, fingerprint: str, payload: dict) -> None:
    """Writes the cache row (insert or replace). A row inserted meanwhile by another process is replaced, not an error.
    The caller commits."""
    row = _current(db, project_id, kind)
    if row is None:
        try:
            with db.begin_nested():
                db.add(IntelCache(project_id=project_id, kind=kind, fingerprint=fingerprint, payload=payload))
            return
        except IntegrityError:
            row = _current(db, project_id, kind)
            if row is None:
                raise
    row.fingerprint, row.payload, row.hits, row.created_at = fingerprint, payload, 0, utcnow()


def cached(db: Session, project_id: str, kind: str, build: Callable[[], dict], *, today: date | None = None, extra: str = "") -> tuple[dict, bool]:
    """Returns (payload, from_cache). Rebuilds when the project's data fingerprint (or `extra`, e.g. settings) changed."""
    fp = f"v{SNAPSHOT_VERSION}:{project_fingerprint(db, project_id, today)}" + (f":{extra}" if extra else "")
    with project_lock(db, project_id, kind):
        row = _current(db, project_id, kind)  # after the lock: a concurrent request may just have built it
        if row is not None and row.fingerprint == fp:
            db.execute(update(IntelCache).where(IntelCache.id == row.id).values(hits=IntelCache.hits + 1))
            db.commit()
            return row.payload, True
        payload = build()
        store(db, project_id, kind, fp, payload)
        db.commit()
    return payload, False


def _build_snapshot(db: Session, p: Project, today: date) -> dict:
    meetings = list(db.scalars(select(Meeting).where(Meeting.project_id == p.id).order_by(Meeting.meeting_date, Meeting.created_at)))
    minutes = {m.meeting_id: m for m in db.scalars(select(MeetingMinutes).where(MeetingMinutes.meeting_id.in_([m.id for m in meetings])))} if meetings else {}
    tasks = queries.list_tasks(db, project=p.id, status="ALL", today=today, limit=100_000)
    mentions: dict[str, list[dict]] = {}
    for tm in db.scalars(select(TaskMention).where(TaskMention.project_id == p.id).order_by(TaskMention.meeting_date)):
        mentions.setdefault(tm.action_item_id, []).append({"meeting_id": tm.meeting_id, "date": tm.meeting_date.isoformat() if tm.meeting_date else None,
                                                           "kind": tm.kind, "status": tm.status_text})
    changes = list(db.scalars(select(ActionItemHistory).where(ActionItemHistory.project_id == p.id).order_by(ActionItemHistory.created_at)))
    findings = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.project_id == p.id, ContinuityFinding.active.is_(True))
                               .order_by(ContinuityFinding.created_at)))
    docs = list(db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.project_id == p.id)))
    past = [m for m in meetings if m.meeting_date <= today]
    return {
        "project": {"id": p.id, "code": p.project_code, "name": p.name, "status": p.status, "goal": p.goal, "start_date": p.start_date.isoformat() if p.start_date else None,
                    "end_date": p.end_date.isoformat() if p.end_date else None},
        "today": today.isoformat(),
        "meetings": [{"id": m.id, "date": m.meeting_date.isoformat(), "title": m.title, "status": m.status, "has_minutes": m.id in minutes,
                      "summary": (minutes[m.id].meeting_summary if m.id in minutes else None), "upcoming": m.meeting_date > today,
                      "next_checks": list(minutes[m.id].next_meeting_checks or []) if m.id in minutes else []} for m in meetings],
        "latest_meeting_id": past[-1].id if past else None,
        "tasks": [{"id": t.id, "task": t.task, "assignee": t.assignee, "status": t.status, "display_status": t.display_status, "is_overdue": t.is_overdue,
                   "closed": t.status in CLOSED, "due_date": t.due_date.isoformat() if t.due_date else None, "deadline": t.deadline, "meeting_id": t.meeting_id,
                   "meeting_date": t.meeting_date.isoformat(), "related_action_item_id": t.related_action_item_id, "evidence": t.evidence, "timestamp": t.timestamp,
                   "mentions": mentions.get(t.id, [])} for t in tasks],
        "decisions": [{"kind": d.kind, "id": d.id, "content": d.content, "status": d.status, "meeting_id": d.meeting_id,
                       "meeting_date": d.meeting_date.isoformat() if d.meeting_date else None, "evidence": d.evidence, "timestamp": d.timestamp,
                       "previous": d.previous, "replaced_by": d.replaced_by} for d in queries.list_decisions(db, project=p.id)],
        "issues": [{"kind": i.kind, "id": i.id, "content": i.content, "status": i.status, "severity": i.severity, "meeting_id": i.meeting_id,
                    "meeting_date": i.meeting_date.isoformat() if i.meeting_date else None} for i in queries.list_issues(db, project=p.id)],
        "changes": [{"task_id": h.action_item_id, "field": h.field, "old": h.old_value, "new": h.new_value, "by": h.changed_by, "source": h.source,
                     "at": h.created_at.isoformat(), "evidence": h.evidence} for h in changes],
        "findings": [{"id": f.id, "meeting_id": f.meeting_id, "type": f.finding_type, "aspect": f.aspect, "target_type": f.target_type, "target_ref": f.target_ref,
                      "ref_meeting_id": f.ref_meeting_id, "subject": f.subject, "before": f.before, "after": f.after, "evidence": f.evidence,
                      "timestamp": f.timestamp, "review_status": f.review_status} for f in findings],
        "documents": [{"id": d.id, "title": d.title, "file_type": d.file_type, "text_status": d.text_status, "uploaded_at": d.uploaded_at.isoformat()} for d in docs],
        "counts": {"meetings": len(meetings), "meetings_held": len(past), "tasks": len(tasks), "open_tasks": sum(1 for t in tasks if t.status not in CLOSED),
                   "overdue_tasks": sum(1 for t in tasks if t.is_overdue), "documents": len(docs), "findings": len(findings)},
    }


def snapshot(db: Session, project_id: str, *, today: date | None = None) -> tuple[dict, bool]:
    """(normalised project data, from_cache). Every item keeps the ids needed to show its source."""
    today = today or date.today()
    p = db.get(Project, project_id)
    if p is None:
        raise IntelError("프로젝트를 찾을 수 없습니다.", 404)
    return cached(db, project_id, "snapshot", lambda: _build_snapshot(db, p, today), today=today)


def search(db: Session, project_id: str, query: str, **kw):
    """Meetings + documents of ONE project (app.services.knowledge.search). Never across projects."""
    from app.services.knowledge import search as ksearch  # noqa: PLC0415

    if db.get(Project, project_id) is None:
        raise IntelError("프로젝트를 찾을 수 없습니다.", 404)
    return ksearch.search(db, project_id, query, **kw)
