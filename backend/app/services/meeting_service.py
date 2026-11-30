"""Meeting queries and mutations used by the API routers."""

import logging
import re
from datetime import UTC, date, datetime

from sqlalchemy import String, case, cast, func, or_, select, union
from sqlalchemy.orm import Session, selectinload

from app.models import ActionItem, Document, DocumentChunk, Job, Meeting, MeetingMinutes, MeetingRelation, Project, ProjectDecision, ProjectIssue, ProjectMemory, Transcript
from app.schemas.meeting import (
    ACTIVE_JOB_STATUSES,
    CLOSED_ACTION_STATUSES,
    ActionItemOut,
    ActionItemWithMeeting,
    ActiveJobOut,
    DashboardOut,
    MeetingCreate,
    MeetingOut,
    MinutesOut,
    MinutesUpdate,
    RecentDocumentOut,
)
from app.agents import continuity_agent
from app.services import storage
from app.services import task as task_service

log = logging.getLogger(__name__)


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


def _usable_project(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise NotFoundError("프로젝트를 찾을 수 없습니다.")
    if p.status == "ARCHIVED":
        raise ConflictError(f"보관된 프로젝트({p.name})에는 회의를 연결할 수 없습니다. 프로젝트 상태를 먼저 변경하세요.")
    return p


def _like(q: str) -> str:
    """LIKE pattern with user wildcards escaped (values are always bound parameters)."""
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def get_meeting(db: Session, meeting_id: str) -> Meeting:
    m = db.get(Meeting, meeting_id, options=[selectinload(Meeting.audio)])
    if m is None:
        raise NotFoundError("회의를 찾을 수 없습니다.")
    return m


def create_meeting(db: Session, data: MeetingCreate, created_by: str | None = None) -> Meeting:
    if data.project_id:
        _usable_project(db, data.project_id)
    m = Meeting(**data.model_dump(), status="PENDING", created_by=created_by)
    db.add(m)
    db.commit()
    db.refresh(m)
    log.info("Created meeting %s", m.id)
    return m


def list_meetings(
    db: Session,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: str | None = None,
    limit: int = 200,
    project: str | None = None,
    visible=None,
) -> list[Meeting]:
    """`project`: a project id, or "none" for meetings without a project. `visible` (access.Visible): only what the user may see."""
    stmt = select(Meeting).options(selectinload(Meeting.audio))
    if visible is not None and (c := visible.meeting_clause()) is not None:
        stmt = stmt.where(c)
    if project == "none":
        stmt = stmt.where(Meeting.project_id.is_(None))
    elif project:
        stmt = stmt.where(Meeting.project_id == project)
    if status:
        stmt = stmt.where(Meeting.status == status)
    if date_from:
        stmt = stmt.where(Meeting.meeting_date >= date_from)
    if date_to:
        stmt = stmt.where(Meeting.meeting_date <= date_to)
    if q and q.strip():
        pat = _like(q.strip())
        content_hits = union(
            select(Transcript.meeting_id).where(Transcript.full_text.ilike(pat, escape="\\")),
            select(MeetingMinutes.meeting_id).where(MeetingMinutes.meeting_summary.ilike(pat, escape="\\")),
            select(MeetingMinutes.meeting_id).where(cast(MeetingMinutes.discussion_items, String).ilike(pat, escape="\\")),
            select(ActionItem.meeting_id).where(ActionItem.task.ilike(pat, escape="\\")),
        )
        stmt = stmt.where(
            or_(
                Meeting.title.ilike(pat, escape="\\"),
                Meeting.purpose.ilike(pat, escape="\\"),
                cast(Meeting.attendees, String).ilike(pat, escape="\\"),
                cast(Meeting.agenda, String).ilike(pat, escape="\\"),
                Meeting.id.in_(content_hits),
            )
        )
    stmt = stmt.order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def delete_meeting(db: Session, meeting_id: str) -> None:
    m = get_meeting(db, meeting_id)
    if db.scalar(select(Job.id).where(Job.meeting_id == m.id, Job.status.in_([s for s in ACTIVE_JOB_STATUSES if s != "PENDING"]))):
        raise ValueError("처리 중인 회의는 삭제할 수 없습니다. 처리가 끝난 뒤 다시 시도하세요.")
    from app.services.si import trace  # noqa: PLC0415

    trace.retire_for_meeting(db, m.id, by="meeting-delete")  # SI-C: stored links to it and to its records (same commit)
    db.delete(m)
    db.commit()
    storage.delete_meeting_files(meeting_id)
    log.info("Deleted meeting %s", meeting_id)


def minutes_out(db: Session, meeting_id: str) -> MinutesOut | None:
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting_id))
    if mn is None:
        return None
    items = db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id).order_by(ActionItem.position)).all()
    return MinutesOut(
        meeting_id=meeting_id,
        meeting_summary=mn.meeting_summary,
        discussion_items=mn.discussion_items,
        decisions=mn.decisions,
        action_items=[ActionItemOut.model_validate(a) for a in items],
        open_issues=mn.open_issues,
        next_meeting_checks=mn.next_meeting_checks,
        llm_model=mn.llm_model,
        review_notes=mn.review_notes or [],
        edited=mn.edited,
        updated_at=mn.updated_at,
        historical_context=mn.historical_context,
        continuity_analysis=_continuity_for_display(db, mn),
    )


def _continuity_for_display(db: Session, mn: MeetingMinutes) -> dict | None:
    """Display enrichment must never break reading or saving minutes: fall back to the stored analysis."""
    try:
        return continuity_agent.annotate(db, mn)
    except Exception:  # noqa: BLE001
        log.exception("Could not annotate continuity of meeting %s", mn.meeting_id)
        return {k: v for k, v in (mn.continuity or {}).items() if k != "answers"} or None


def save_minutes(
    db: Session,
    meeting_id: str,
    data: MinutesUpdate,
    *,
    llm_model: str | None = None,
    edited: bool = True,
    review_notes: list[str] | None = None,
    historical_context: dict | None = None,
    continuity: dict | None = None,
    changed_by: str = "user",
) -> MinutesOut:
    """Replace the minutes and action items. Existing action item ids are kept."""
    meeting = get_meeting(db, meeting_id)
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting_id))
    if mn is None:
        mn = MeetingMinutes(meeting_id=meeting_id, llm_model=llm_model or "")
        db.add(mn)
    mn.meeting_summary = data.meeting_summary.strip()
    mn.discussion_items = [d.model_dump() for d in data.discussion_items]
    mn.decisions = [d.model_dump() for d in data.decisions]
    mn.open_issues = data.open_issues
    mn.next_meeting_checks = data.next_meeting_checks
    mn.edited = edited
    if llm_model is not None:
        mn.llm_model = llm_model
    if review_notes is not None:  # set by AI analysis; user edits keep the existing notes
        mn.review_notes = review_notes
        mn.historical_context = historical_context  # each AI analysis records what it was given
        mn.continuity = continuity
    mn.updated_at = datetime.now(UTC)

    existing = {a.id: a for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id))}
    keep: set[str] = set()
    for pos, item in enumerate(data.action_items):
        row = existing.get(item.id or "")
        if row is None:
            row = ActionItem(meeting_id=meeting_id)
            db.add(row)
        elif edited:  # a user edit of an existing task: keep its change history (PHASE E)
            for f in ("task", "assignee", "deadline", "status"):
                task_service.record_change(db, row, f, getattr(row, f), getattr(item, f), by=changed_by, source="MINUTES_EDIT")
        values = item.model_dump(exclude={"id"})
        for k, v in values.items():
            setattr(row, k, v)
        row.position = pos
        row.project_id = meeting.project_id  # tasks always follow their meeting's project
        db.flush()
        keep.add(row.id)
    for aid, row in existing.items():
        if aid not in keep:
            db.delete(row)
    db.commit()
    return minutes_out(db, meeting_id)  # type: ignore[return-value]


def update_action_status(db: Session, meeting_id: str, item_id: str, status: str, *, changed_by: str = "user") -> ActionItem:
    row = db.scalar(select(ActionItem).where(ActionItem.id == item_id, ActionItem.meeting_id == meeting_id))
    if row is None:
        raise NotFoundError("후속 업무를 찾을 수 없습니다.")
    task_service.apply_changes(db, row, {"status": status}, by=changed_by, source="MEETING_SCREEN")
    db.commit()
    return row


def list_action_items(db: Session, status: str | None = None, assignee: str | None = None, limit: int = 500, visible=None) -> list[ActionItemWithMeeting]:
    order = case({"DELAYED": 0, "IN_PROGRESS": 1, "PENDING": 2, "UNKNOWN": 3, "ON_HOLD": 4, "DONE": 5, "COMPLETED": 5, "CANCELLED": 6}, value=ActionItem.status, else_=3)
    stmt = (
        select(ActionItem, Meeting.title, Meeting.meeting_date)
        .join(Meeting, Meeting.id == ActionItem.meeting_id)
        .order_by(order, Meeting.meeting_date.desc(), ActionItem.position)
        .limit(limit)
    )
    if status == "OPEN":
        stmt = stmt.where(ActionItem.status.not_in(CLOSED_ACTION_STATUSES))
    elif status:
        stmt = stmt.where(ActionItem.status == status)
    if assignee:
        stmt = stmt.where(ActionItem.assignee == assignee)
    if visible is not None and (c := visible.task_clause()) is not None:
        stmt = stmt.where(c)
    return [
        ActionItemWithMeeting(**ActionItemOut.model_validate(a).model_dump(), meeting_id=a.meeting_id, meeting_title=title, meeting_date=d)
        for a, title, d in db.execute(stmt)
    ]


def dashboard(db: Session, visible=None) -> DashboardOut:
    """`visible` (access.Visible, SI-K): counts and lists only over what the user may see (None / ADMIN: everything)."""
    today = date.today()
    month_start = today.replace(day=1)
    mc = visible.meeting_clause() if visible is not None else None
    tc = visible.task_clause() if visible is not None else None

    def mw(stmt):  # meetings the user may see
        return stmt if mc is None else stmt.where(mc)

    seen = None if mc is None else select(Meeting.id).where(mc)
    titles = dict(db.execute(mw(select(Meeting.id, Meeting.title))).all())
    jobs = select(Job).where(Job.status.in_([*ACTIVE_JOB_STATUSES, "FAILED"]))
    active = db.scalars((jobs if seen is None else jobs.where(Job.meeting_id.in_(seen))).order_by(Job.updated_at.desc()).limit(20)).all()
    # Only show a job if it is still the meeting's latest (a retried FAILED job is history).
    latest = dict(db.execute(mw(select(Meeting.id, Meeting.latest_job_id))).all())
    active = [j for j in active if latest.get(j.meeting_id) == j.id][:5]
    dq = select(Document) if seen is None else select(Document).where(Document.meeting_id.in_(seen))
    docs = db.scalars(dq.order_by(Document.created_at.desc()).limit(5)).all()
    open_q = select(func.count()).select_from(ActionItem).where(ActionItem.status.not_in(CLOSED_ACTION_STATUSES))
    return DashboardOut(
        total_meetings=db.scalar(mw(select(func.count()).select_from(Meeting))) or 0,
        meetings_this_month=db.scalar(mw(select(func.count()).select_from(Meeting).where(Meeting.meeting_date >= month_start))) or 0,
        processing=db.scalar(mw(select(func.count()).select_from(Meeting).where(Meeting.status.in_(ACTIVE_JOB_STATUSES), Meeting.latest_job_id.is_not(None)))) or 0,
        open_action_items=db.scalar(open_q if tc is None else open_q.where(tc)) or 0,
        recent_meetings=[MeetingOut.model_validate(m) for m in db.scalars(mw(select(Meeting).options(selectinload(Meeting.audio))).order_by(Meeting.created_at.desc()).limit(5))],
        active_jobs=[ActiveJobOut(meeting_title=titles.get(j.meeting_id, "-"), **_job_dict(j)) for j in active],
        recent_documents=[RecentDocumentOut(meeting_title=titles.get(d.meeting_id, "-"), id=d.id, meeting_id=d.meeting_id, filename=d.filename, size_bytes=d.size_bytes, created_at=d.created_at) for d in docs],
        recent_action_items=list_action_items(db, status="OPEN", limit=6, visible=visible),
    )


def _job_dict(j: Job) -> dict:
    return {k: getattr(j, k) for k in ("id", "meeting_id", "status", "progress", "message", "error", "created_at", "updated_at")}


_PARTICLES = {"이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"), "을": ("을", "를"), "를": ("을", "를"), "과": ("과", "와"), "와": ("과", "와")}


def _has_batchim(word: str) -> bool:
    ch = word.strip()[-1:] if word.strip() else ""
    code = ord(ch) - 0xAC00 if ch else -1
    return 0 <= code < 11172 and code % 28 != 0


def _rename(text: str, mapping: dict[str, str]) -> str:
    """Replaces '화자 N' labels (not '화자 1' inside '화자 10') and fixes the particle
    right after it: '화자 2가' → '박정우 책임이'."""
    for label, name in mapping.items():
        def repl(m: re.Match, name: str = name) -> str:
            p = m.group(1)
            if p and p in _PARTICLES:
                p = _PARTICLES[p][0] if _has_batchim(name) else _PARTICLES[p][1]
            return name + (p or "")

        text = re.sub(rf"{re.escape(label)}(?!\d)(이|가|은|는|을|를|과|와)?(?![가-힣])", repl, text)
        text = re.sub(rf"{re.escape(label)}(?!\d)", name, text)  # labels followed by other text
    return text


def set_speaker_names(db: Session, meeting: Meeting, names: dict[str, str]) -> Meeting:
    """Stores the user's names for diarized speakers and applies them to the existing
    minutes text (so no re-analysis is needed). Previously given names are replaced too."""
    transcript = db.scalar(select(Transcript).where(Transcript.meeting_id == meeting.id))
    labels = {s.get("speaker") for s in (transcript.segments if transcript else []) if s.get("speaker")}
    unknown = set(names) - labels
    if unknown:
        raise ValueError(f"전사문에 없는 화자입니다: {', '.join(sorted(unknown))}")
    old = meeting.speaker_names or {}
    # What currently appears in the minutes for each label → what it should become.
    mapping = {old.get(label, label): names.get(label, label) for label in labels if old.get(label, label) != names.get(label, label)}

    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == meeting.id))
    if mn is not None and mapping:
        mn.meeting_summary = _rename(mn.meeting_summary, mapping)
        mn.discussion_items = [d | {"speaker": _rename(d.get("speaker", ""), mapping), "content": _rename(d.get("content", ""), mapping)} for d in mn.discussion_items]
        mn.decisions = [d | {"content": _rename(d.get("content", ""), mapping)} for d in mn.decisions]
        mn.open_issues = [_rename(x, mapping) for x in mn.open_issues]
        mn.next_meeting_checks = [_rename(x, mapping) for x in mn.next_meeting_checks]
        for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting.id)):
            a.assignee = _rename(a.assignee, mapping)
            a.task = _rename(a.task, mapping)
    meeting.speaker_names = names or None
    db.commit()
    db.refresh(meeting)
    return meeting


def project_records_for_meeting(db: Session, meeting: Meeting) -> dict[str, int]:
    """Project-level records of the meeting's current project that point at this meeting."""
    if not meeting.project_id:
        return {}
    pid, mid = meeting.project_id, meeting.id

    def n(model, *conds) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.project_id == pid, *conds)) or 0

    counts = {  # user-confirmed records only; rejections are mere "do not propose again" markers
        "decisions": n(ProjectDecision, ProjectDecision.meeting_id == mid, ProjectDecision.review_status == "CONFIRMED"),
        "issues": n(ProjectIssue, ProjectIssue.meeting_id == mid, ProjectIssue.review_status == "CONFIRMED"),
        "relations": n(MeetingRelation, or_(MeetingRelation.source_meeting_id == mid, MeetingRelation.target_meeting_id == mid)),
        "memory": n(ProjectMemory, ProjectMemory.source_meeting_id == mid, ProjectMemory.review_status == "CONFIRMED"),
    }
    return {k: v for k, v in counts.items() if v}


def set_meeting_project(db: Session, meeting: Meeting, project_id: str | None) -> Meeting:
    """Links, moves or unlinks a meeting. Its action items follow; search chunks are rebuilt later.

    Refused when the current project already holds records derived from this meeting
    (they would otherwise reference a meeting of another project)."""
    if meeting.project_id == project_id:
        return meeting
    if project_id:
        _usable_project(db, project_id)
    held = project_records_for_meeting(db, meeting)
    if held:
        labels = {"decisions": "결정사항", "issues": "이슈", "relations": "회의 관계", "memory": "프로젝트 메모리"}
        detail = ", ".join(f"{labels[k]} {v}건" for k, v in held.items())
        raise ConflictError(f"이 회의에서 나온 프로젝트 기록({detail})이 현재 프로젝트에 있어 연결을 바꿀 수 없습니다. 해당 기록을 먼저 정리하세요.")
    db.query(DocumentChunk).filter(DocumentChunk.meeting_id == meeting.id).delete(synchronize_session=False)
    for model, col in ((ProjectDecision, ProjectDecision.meeting_id), (ProjectIssue, ProjectIssue.meeting_id), (ProjectMemory, ProjectMemory.source_meeting_id)):
        db.query(model).filter(col == meeting.id, model.review_status != "CONFIRMED").delete(synchronize_session=False)
    db.query(ActionItem).filter(ActionItem.meeting_id == meeting.id).update({ActionItem.project_id: project_id}, synchronize_session=False)
    meeting.project_id = project_id
    db.commit()
    db.refresh(meeting)
    log.info("Meeting %s project -> %s", meeting.id, project_id)
    return meeting
