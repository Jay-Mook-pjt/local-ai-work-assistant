"""Meeting CRUD, transcript, minutes, action items, documents, email history, dashboard."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from sqlalchemy import select

from app.api.deps import DB, MeetingDelete, MeetingDep, MeetingEdit, MeetingMemory, check_meeting
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import EmailHistory, Meeting, Project, Transcript
from app.schemas.meeting import (
    ActionItemOut,
    ActionItemStatusUpdate,
    ActionItemWithMeeting,
    DashboardOut,
    DocumentOut,
    EmailHistoryOut,
    JobStatus,
    MeetingCreate,
    MeetingOut,
    MeetingProjectUpdate,
    MinutesOut,
    MinutesUpdate,
    SpeakerNamesUpdate,
    TranscriptOut,
)
from app.schemas.project import HistoryContextOut, MemoryApplyIn, MemoryProposalsOut
from app.services import meeting_service, memory_service, project_service

router = APIRouter(prefix="/api", tags=["meetings"])


@router.post("/meetings", response_model=MeetingOut, status_code=status.HTTP_201_CREATED)
@access.policy("meeting.create")
def create_meeting(body: MeetingCreate, db: DB, request: Request) -> MeetingOut:
    if body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "meeting.create", body.project_id)
    try:
        return MeetingOut.model_validate(meeting_service.create_meeting(db, body, created_by=actor(request)))
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except meeting_service.ConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/meetings", response_model=list[MeetingOut])
@access.policy("login")
def list_meetings(
    db: DB,
    request: Request,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    status_: Annotated[JobStatus | None, Query(alias="status")] = None,
    project: Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")] = None,
) -> list[MeetingOut]:
    vis = access.Visible(db, current_user(request))
    return [MeetingOut.model_validate(m) for m in meeting_service.list_meetings(db, q, date_from, date_to, status_, project=project, visible=vis)]


@router.get("/meetings/{id}", response_model=MeetingOut)
@access.policy("project.view")
def get_meeting(meeting: MeetingDep) -> MeetingOut:
    return MeetingOut.model_validate(meeting)


@router.get("/meetings/{id}/history", response_model=HistoryContextOut | None)
@access.policy("project.view")
def meeting_history(meeting: MeetingDep, db: DB) -> HistoryContextOut | None:
    """Past meetings of this meeting's project related to it (null when it has no project)."""
    return project_service.meeting_history_context(db, meeting)


@router.get("/meetings/{id}/memory-proposals", response_model=MemoryProposalsOut)
@access.policy("project.view")
def memory_proposals(meeting: MeetingDep, db: DB) -> MemoryProposalsOut:
    """What this meeting's minutes would add to the project memory (nothing is saved)."""
    try:
        return memory_service.proposals(db, meeting)
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/meetings/{id}/memory-proposals", response_model=MemoryProposalsOut)
@access.policy("memory.decide")
def apply_memory_proposals(meeting: MeetingMemory, body: MemoryApplyIn, db: DB, request: Request) -> MemoryProposalsOut:
    """User approval: accepted items become CONFIRMED project records, rejected ones are not proposed again."""
    try:
        out = memory_service.apply(db, meeting, body, by=actor(request))
        audit_request(db, request, "MEMORY_DECISION", target_type="meeting", target_id=meeting.id, project_id=meeting.project_id,
                      detail={"items": [i.model_dump() for i in body.items]})
        return out
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.delete("/meetings/{id}/memory-records/{record_id}", response_model=MemoryProposalsOut)
@access.policy("memory.decide")
def revoke_memory_record(meeting: MeetingMemory, record_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")], db: DB, request: Request) -> MemoryProposalsOut:
    try:
        out = memory_service.revoke(db, meeting, record_id)
        audit_request(db, request, "MEMORY_REVOKE", target_type="project_record", target_id=record_id, project_id=meeting.project_id, detail={"meeting_id": meeting.id})
        return out
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.put("/meetings/{id}/project", response_model=MeetingOut)
@access.policy("meeting.edit")
def set_project(meeting: MeetingEdit, body: MeetingProjectUpdate, db: DB, request: Request) -> MeetingOut:
    """Link the meeting to a project (or unlink with null). Action items follow the meeting."""
    if body.project_id and body.project_id != meeting.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "meeting.create", body.project_id)  # SI-K: moving in = registering a meeting there
    if meeting.project_id and body.project_id != meeting.project_id:  # leaving the project hides it from the project's members
        check_meeting(db, request, meeting, "meeting.delete")
    try:
        before = meeting.project_id
        out = MeetingOut.model_validate(meeting_service.set_meeting_project(db, meeting, body.project_id))
        if before != body.project_id:
            audit_request(db, request, "PROJECT_LINK", target_type="meeting", target_id=meeting.id, project_id=body.project_id or before,
                          detail={"from": before, "to": body.project_id})
        return out
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except meeting_service.ConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/meetings/{id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("meeting.delete")
def delete_meeting(meeting: MeetingDelete, db: DB, request: Request) -> Response:
    """Deletes the meeting, its DB rows and every stored file (audio, transcript, documents)."""
    meta = {"title": meeting.title, "meeting_date": meeting.meeting_date.isoformat()}
    mid, pid = meeting.id, meeting.project_id
    try:
        meeting_service.delete_meeting(db, meeting.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    audit_request(db, request, "DELETE", target_type="meeting", target_id=mid, project_id=pid, detail=meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/meetings/{id}/transcript", response_model=TranscriptOut | None)
@access.policy("project.view")
def get_transcript(meeting: MeetingDep, db: DB) -> TranscriptOut | None:
    t = db.scalar(select(Transcript).where(Transcript.meeting_id == meeting.id))
    return TranscriptOut.model_validate(t) if t else None


@router.put("/meetings/{id}/speakers", response_model=MeetingOut)
@access.policy("meeting.edit")
def set_speakers(meeting: MeetingEdit, body: SpeakerNamesUpdate, db: DB) -> MeetingOut:
    """Names diarized speakers ('화자 1' → '김민수 과장'); also updates the current minutes."""
    try:
        return MeetingOut.model_validate(meeting_service.set_speaker_names(db, meeting, body.names))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/meetings/{id}/minutes", response_model=MinutesOut | None)
@access.policy("project.view")
def get_minutes(meeting: MeetingDep, db: DB) -> MinutesOut | None:
    return meeting_service.minutes_out(db, meeting.id)


@router.put("/meetings/{id}/minutes", response_model=MinutesOut)
@access.policy("meeting.edit")
def update_minutes(meeting: MeetingEdit, body: MinutesUpdate, db: DB, request: Request) -> MinutesOut:
    out = meeting_service.save_minutes(db, meeting.id, body, edited=True, changed_by=actor(request))
    audit_request(db, request, "MINUTES_EDIT", target_type="meeting", target_id=meeting.id, project_id=meeting.project_id)
    return out


@router.patch("/meetings/{id}/action-items/{item_id}", response_model=ActionItemOut)
@access.policy("meeting.edit")
def update_action_item(meeting: MeetingEdit, item_id: str, body: ActionItemStatusUpdate, db: DB, request: Request) -> ActionItemOut:
    try:
        row = meeting_service.update_action_status(db, meeting.id, item_id, body.status, changed_by=actor(request))
        audit_request(db, request, "STATUS_CHANGE", target_type="action_item", target_id=item_id, project_id=meeting.project_id, detail={"status": body.status})
        return ActionItemOut.model_validate(row)
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/meetings/{id}/documents", response_model=list[DocumentOut])
@access.policy("project.view")
def list_meeting_documents(meeting: MeetingDep) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in meeting.documents]


@router.get("/meetings/{id}/emails", response_model=list[EmailHistoryOut])
@access.policy("project.view")
def list_meeting_emails(meeting: MeetingDep) -> list[EmailHistoryOut]:
    return [EmailHistoryOut.model_validate(e) for e in meeting.emails]


@router.get("/action-items", response_model=list[ActionItemWithMeeting])
@access.policy("login")
def list_action_items(
    db: DB,
    request: Request,
    status_: Annotated[Literal["OPEN", "PENDING", "IN_PROGRESS", "DONE", "COMPLETED", "DELAYED", "ON_HOLD", "CANCELLED", "UNKNOWN"] | None, Query(alias="status")] = None,
    assignee: Annotated[str | None, Query(max_length=200)] = None,
) -> list[ActionItemWithMeeting]:
    return meeting_service.list_action_items(db, status_, assignee, visible=access.Visible(db, current_user(request)))


@router.get("/emails", response_model=list[EmailHistoryOut])
@access.policy("login")
def list_emails(db: DB, request: Request) -> list[EmailHistoryOut]:
    stmt = select(EmailHistory).join(Meeting, Meeting.id == EmailHistory.meeting_id)
    stmt = access.where(stmt, access.Visible(db, current_user(request)).meeting_clause())
    return [EmailHistoryOut.model_validate(e) for e in db.scalars(stmt.order_by(EmailHistory.sent_at.desc()).limit(500))]


@router.get("/dashboard", response_model=DashboardOut)
@access.policy("login")
def dashboard(db: DB, request: Request) -> DashboardOut:
    from app.services import dashboard as overview_service  # noqa: PLC0415

    vis = access.Visible(db, current_user(request))  # SI-K: an ADMIN sees everything (the original numbers)
    out = meeting_service.dashboard(db, visible=vis)  # the original fields, unchanged
    out.overview = overview_service.overview(db, visible=vis).model_dump(mode="json")
    return out
