"""Project management (PHASE 8-1).

Scope rule: a meeting belongs to a project only through meetings.project_id; every
aggregate here is computed from that column so other projects' data never leaks in.
Deleting a project never deletes meetings or minutes — they are unlinked first.
"""

import logging
from datetime import date

from sqlalchemy import String, case, cast, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.models import ActionItem, Document, DocumentChunk, KnowledgeDocument, Meeting, MeetingMinutes, MeetingRelation, Project, ProjectDecision, ProjectIssue, ProjectMemory, Transcript
from app.schemas.meeting import UNKNOWN
from app.schemas.project import (
    CLOSED_TASK_STATUSES,
    HistoryContextOut,
    HistorySearchIn,
    PastMeetingRef,
    PastReference,
    ProjectActionItemOut,
    ProjectDecisionOut,
    ProjectDecisionsOut,
    ProjectDeletePreview,
    ProjectExportOut,
    ProjectIn,
    ProjectIssueOut,
    ProjectIssuesOut,
    ProjectMemoryOut,
    ProjectOut,
    RecordedDecision,
    RecordedIssue,
)
from app.services.knowledge import index as knowledge_index
from app.services.meeting_service import _like

log = logging.getLogger(__name__)


class ProjectError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def get(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise ProjectError("프로젝트를 찾을 수 없습니다.", 404)
    return p


def _code_taken(db: Session, code: str, exclude_id: str | None = None) -> bool:
    stmt = select(Project.id).where(func.lower(Project.project_code) == code.lower())
    if exclude_id:
        stmt = stmt.where(Project.id != exclude_id)
    return db.scalar(stmt) is not None


def _stats(db: Session, ids: list[str]) -> dict[str, tuple[int, int, date | None]]:
    """{project_id: (meeting_count, open_action_count, last_meeting_date)}."""
    if not ids:
        return {}
    meetings = {
        pid: (n, last)
        for pid, n, last in db.execute(
            select(Meeting.project_id, func.count(Meeting.id), func.max(Meeting.meeting_date)).where(Meeting.project_id.in_(ids)).group_by(Meeting.project_id)
        )
    }
    open_actions = dict(
        db.execute(
            select(Meeting.project_id, func.count(ActionItem.id))
            .join(Meeting, Meeting.id == ActionItem.meeting_id)
            .where(Meeting.project_id.in_(ids), ActionItem.status.not_in(CLOSED_TASK_STATUSES))
            .group_by(Meeting.project_id)
        ).all()
    )
    return {pid: (meetings.get(pid, (0, None))[0], open_actions.get(pid, 0), meetings.get(pid, (0, None))[1]) for pid in ids}


def to_out(db: Session, p: Project) -> ProjectOut:
    n, open_n, last = _stats(db, [p.id])[p.id]
    return ProjectOut.model_validate(p).model_copy(update={"meeting_count": n, "open_action_count": open_n, "last_meeting_date": last})


def list_projects(db: Session, q: str | None = None, status: str | None = None, include_archived: bool = False,
                  visible: set[str] | None = None) -> list[ProjectOut]:
    """`visible`: ids the user may see (SI-C project membership); None = all (ADMIN)."""
    stmt = select(Project)
    if visible is not None:
        stmt = stmt.where(Project.id.in_(visible))
    if status:
        stmt = stmt.where(Project.status == status)
    elif not include_archived:
        stmt = stmt.where(Project.status != "ARCHIVED")
    if q and q.strip():
        pat = _like(q.strip())
        stmt = stmt.where(
            or_(
                Project.name.ilike(pat, escape="\\"),
                Project.project_code.ilike(pat, escape="\\"),
                Project.description.ilike(pat, escape="\\"),
                Project.customer_name.ilike(pat, escape="\\"),
                Project.manager.ilike(pat, escape="\\"),
                cast(Project.keywords, String).ilike(pat, escape="\\"),
            )
        )
    rows = list(db.scalars(stmt.order_by(Project.updated_at.desc())))
    stats = _stats(db, [p.id for p in rows])
    out = [
        ProjectOut.model_validate(p).model_copy(update={"meeting_count": stats[p.id][0], "open_action_count": stats[p.id][1], "last_meeting_date": stats[p.id][2]})
        for p in rows
    ]
    # Most recently met first; projects without meetings keep their updated_at order.
    return sorted(out, key=lambda o: o.last_meeting_date or date.min, reverse=True)


OPTIONAL_UPDATE_FIELDS = ("scope",)


def create(db: Session, data: ProjectIn) -> Project:
    if _code_taken(db, data.project_code):
        raise ProjectError(f"이미 사용 중인 프로젝트 코드입니다: {data.project_code}", 409)
    p = Project(**data.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    log.info("Created project %s (%s)", p.id, p.project_code)
    return p


def update_project(db: Session, project_id: str, data: ProjectIn) -> Project:
    p = get(db, project_id)
    if _code_taken(db, data.project_code, exclude_id=project_id):
        raise ProjectError(f"이미 사용 중인 프로젝트 코드입니다: {data.project_code}", 409)
    for k, v in data.model_dump().items():
        if k in OPTIONAL_UPDATE_FIELDS and k not in data.model_fields_set:
            continue  # SI-C fields: a client that does not send them keeps the stored value
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return p


def delete_preview(db: Session, project_id: str) -> ProjectDeletePreview:
    p = get(db, project_id)

    def count(model, col) -> int:
        return db.scalar(select(func.count()).select_from(model).where(col == p.id)) or 0

    return ProjectDeletePreview(
        project_id=p.id,
        project_code=p.project_code,
        meetings_unlinked=count(Meeting, Meeting.project_id),
        action_items_unlinked=count(ActionItem, ActionItem.project_id),
        decisions_deleted=count(ProjectDecision, ProjectDecision.project_id),
        issues_deleted=count(ProjectIssue, ProjectIssue.project_id),
        relations_deleted=count(MeetingRelation, MeetingRelation.project_id),
        memories_deleted=count(ProjectMemory, ProjectMemory.project_id),
        documents_unlinked=count(KnowledgeDocument, KnowledgeDocument.project_id),
        blocked_reason=_delete_blocker(db, p.id),
        confirm_with=p.project_code,
    )


def _delete_blocker(db: Session, project_id: str) -> str | None:
    """SI-E: requirements and change requests are contract records — never removed with a project (deleted ones count too)."""
    from app.models import ChangeRequest, Defect, Deliverable, Requirement, TestCase, TestRun  # noqa: PLC0415

    n = lambda m: db.scalar(select(func.count()).select_from(m).where(m.project_id == project_id)) or 0  # noqa: E731
    n_req, n_cr, n_dl = n(Requirement), n(ChangeRequest), n(Deliverable)
    n_test = n(TestCase) + n(TestRun) + n(Defect)  # SI-I: test records are evidence of acceptance too
    if n_req or n_cr or n_dl or n_test:
        parts = [f"요구사항 {n_req}건", f"변경 요청 {n_cr}건", f"산출물 {n_dl}건"] + ([f"테스트·결함 기록 {n_test}건"] if n_test else [])
        return f"{'·'.join(parts)}이 있어 삭제할 수 없습니다. 프로젝트를 보관하세요(기록은 모두 유지됩니다)."
    return None


def delete(db: Session, project_id: str, confirm_code: str | None) -> int:
    """Deletes the project after the user re-typed its code. Returns how many meetings were unlinked.

    Meetings, transcripts, minutes, action items, documents and uploaded work documents are kept (project_id → NULL).
    Project-level records (decisions, issues, relations, memory, search chunks) are removed.
    """
    p = get(db, project_id)
    if (confirm_code or "").strip() != p.project_code:
        raise ProjectError("삭제하려면 프로젝트 코드를 정확히 입력하세요. 회의록은 삭제되지 않고 프로젝트 연결만 해제됩니다.", 409)
    if (blocked := _delete_blocker(db, p.id)) is not None:
        raise ProjectError(blocked, 409)
    unlinked = db.execute(update(Meeting).where(Meeting.project_id == p.id).values(project_id=None)).rowcount
    db.execute(update(ActionItem).where(ActionItem.project_id == p.id).values(project_id=None))
    knowledge_index.unlink_project(db, p.id)  # work documents are kept, only unlinked (PHASE F)
    for model in (DocumentChunk, ProjectMemory, MeetingRelation, ProjectIssue, ProjectDecision):
        db.query(model).filter(model.project_id == p.id).delete(synchronize_session=False)
    db.delete(p)
    db.commit()
    log.info("Deleted project %s (%s); %d meeting(s) unlinked, kept", p.id, p.project_code, unlinked)
    return unlinked


# ---- Detail tabs (PHASE 8-2). Every query is filtered by meetings.project_id. -------------


def meetings(db: Session, project_id: str) -> list[Meeting]:
    get(db, project_id)
    return list(
        db.scalars(
            select(Meeting).options(selectinload(Meeting.audio)).where(Meeting.project_id == project_id).order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc())
        )
    )


def action_items(db: Session, project_id: str) -> list[ProjectActionItemOut]:
    get(db, project_id)
    open_first = case((ActionItem.status.in_(CLOSED_TASK_STATUSES), 1), else_=0)
    rows = db.execute(
        select(ActionItem, Meeting.title, Meeting.meeting_date)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .where(Meeting.project_id == project_id)
        .order_by(open_first, Meeting.meeting_date.desc(), ActionItem.position)
    )
    return [
        ProjectActionItemOut(
            id=a.id, task=a.task, assignee=a.assignee, deadline=a.deadline, status=a.status, evidence=a.evidence, timestamp=a.timestamp,
            meeting_id=a.meeting_id, meeting_title=title, meeting_date=d,
        )
        for a, title, d in rows
    ]


def _minutes_rows(db: Session, project_id: str):
    return db.execute(
        select(MeetingMinutes, Meeting.id, Meeting.title, Meeting.meeting_date)
        .join(Meeting, Meeting.id == MeetingMinutes.meeting_id)
        .where(Meeting.project_id == project_id)
        .order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc())
    ).all()


def _with_meeting(db: Session, schema, row):
    """Confirmed record + the title/date of the meeting it came from (for the source link)."""
    m = db.get(Meeting, row.meeting_id) if row.meeting_id else None
    return schema.model_validate(row).model_copy(update={"meeting_title": m.title if m else None, "meeting_date": m.meeting_date if m else None})


def decisions(db: Session, project_id: str) -> ProjectDecisionsOut:
    get(db, project_id)
    confirmed = db.scalars(
        select(ProjectDecision).where(ProjectDecision.project_id == project_id, ProjectDecision.review_status == "CONFIRMED").order_by(ProjectDecision.created_at.desc())
    ).all()
    recorded = [
        RecordedDecision(meeting_id=mid, meeting_title=title, meeting_date=d, content=dec.get("content", ""), evidence=dec.get("evidence", ""), timestamp=dec.get("timestamp", UNKNOWN))
        for mn, mid, title, d in _minutes_rows(db, project_id)
        for dec in (mn.decisions or [])
        if dec.get("content")
    ]
    return ProjectDecisionsOut(confirmed=[_with_meeting(db, ProjectDecisionOut, x) for x in confirmed], recorded=recorded)


def issues(db: Session, project_id: str) -> ProjectIssuesOut:
    get(db, project_id)
    confirmed = db.scalars(
        select(ProjectIssue).where(ProjectIssue.project_id == project_id, ProjectIssue.review_status == "CONFIRMED").order_by(ProjectIssue.created_at.desc())
    ).all()
    recorded: list[RecordedIssue] = []
    for mn, mid, title, d in _minutes_rows(db, project_id):
        base = {"meeting_id": mid, "meeting_title": title, "meeting_date": d}
        recorded += [RecordedIssue(**base, content=t, kind="open_issue") for t in (mn.open_issues or []) if t]
        recorded += [RecordedIssue(**base, content=t, kind="next_meeting_check") for t in (mn.next_meeting_checks or []) if t]
    return ProjectIssuesOut(confirmed=[_with_meeting(db, ProjectIssueOut, x) for x in confirmed], recorded=recorded)


def memories(db: Session, project_id: str) -> list[ProjectMemory]:
    get(db, project_id)
    return list(
        db.scalars(
            select(ProjectMemory)
            .where(ProjectMemory.project_id == project_id, ProjectMemory.review_status == "CONFIRMED")
            .order_by(ProjectMemory.importance.desc(), ProjectMemory.created_at.desc())
        )
    )


# ---- Past-meeting search (PHASE 8-4) ------------------------------------------------------


def _ref(u) -> PastReference:
    from app.services.history_search import unit_reason  # noqa: PLC0415

    return PastReference(
        meeting_id=u.meeting.id, meeting_title=u.meeting.title, meeting_date=u.meeting.meeting_date,
        source_type=u.source_type, source_record_id=u.source_record_id, relevance_reason=unit_reason(u),
        text=u.text, timestamp=u.timestamp, score=round(u.score, 3),
        assignee=u.extra.get("assignee"), deadline=u.extra.get("deadline"), status=u.extra.get("status"), evidence=u.extra.get("evidence"),
    )


def history_context(db: Session, project_id: str, body: HistorySearchIn, *, transcript_text: str = "") -> HistoryContextOut:
    from app.services import history_search  # noqa: PLC0415

    p = get(db, project_id)
    r = history_search.search(
        db, p.id, title=body.title, agenda=body.agenda, purpose=body.purpose, instructions=body.instructions, keywords=p.keywords,
        transcript_text=transcript_text, before=body.meeting_date, exclude_meeting_id=body.exclude_meeting_id, date_from=body.date_from,
        max_meetings=body.max_meetings,
    )
    return HistoryContextOut(
        project_id=p.id,
        query_terms=r.query_terms,
        searched_meetings=r.searched_meetings,
        related_meetings=[
            PastMeetingRef(
                meeting_id=h.meeting.id, meeting_title=h.meeting.title, meeting_date=h.meeting.meeting_date, score=round(h.score, 3),
                relevance_reason=" · ".join(h.reasons) or "이전 회의", matched_terms=h.matched, open_action_count=h.open_actions,
                related_decision_count=h.related_decisions,
            )
            for h in r.meetings
        ],
        evidence=[_ref(u) for u in r.evidence],
        pending_action_items=[_ref(u) for u in r.pending_actions],
        previous_decisions=[_ref(u) for u in r.decisions],
        related_issues=[_ref(u) for u in r.issues],
    )


def meeting_history_context(db: Session, meeting: Meeting) -> HistoryContextOut | None:
    """Context for an existing meeting: its own agenda + its transcript; None if it has no project."""
    if not meeting.project_id:
        return None
    tr = db.scalar(select(Transcript.full_text).where(Transcript.meeting_id == meeting.id)) or ""
    body = HistorySearchIn(
        title=meeting.title, agenda=meeting.agenda, purpose=meeting.purpose, instructions=meeting.instructions,
        meeting_date=meeting.meeting_date, exclude_meeting_id=meeting.id,
    )
    return history_context(db, meeting.project_id, body, transcript_text=tr)



def exports(db: Session, project_id: str) -> list[ProjectExportOut]:
    """Generated minutes documents of this project's meetings (PHASE D Documents tab)."""
    get(db, project_id)
    rows = db.execute(
        select(Document, Meeting.title, Meeting.meeting_date)
        .join(Meeting, Meeting.id == Document.meeting_id)
        .where(Meeting.project_id == project_id)
        .order_by(Document.created_at.desc())
    )
    return [ProjectExportOut(id=d.id, filename=d.filename, size_bytes=d.size_bytes, created_at=d.created_at, meeting_id=d.meeting_id,
                             meeting_title=t, meeting_date=md) for d, t, md in rows]



def memories_out(db: Session, project_id: str) -> list[ProjectMemoryOut]:
    """Confirmed memory with the title/date of the meeting each entry came from."""
    out = []
    for m in memories(db, project_id):
        src = db.get(Meeting, m.source_meeting_id) if m.source_meeting_id else None
        out.append(ProjectMemoryOut.model_validate(m).model_copy(update={"meeting_title": src.title if src else None, "meeting_date": src.meeting_date if src else None}))
    return out
