"""Meeting CRUD, transcript, minutes, action items, documents, email history, dashboard."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Response, status
from sqlalchemy import select

from app.api.deps import DB, MeetingDep
from app.models import EmailHistory, Transcript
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
def create_meeting(body: MeetingCreate, db: DB) -> MeetingOut:
    try:
        return MeetingOut.model_validate(meeting_service.create_meeting(db, body))
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except meeting_service.ConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/meetings", response_model=list[MeetingOut])
def list_meetings(
    db: DB,
    q: Annotated[str | None, Query(max_length=200)] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    status_: Annotated[JobStatus | None, Query(alias="status")] = None,
    project: Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")] = None,
) -> list[MeetingOut]:
    return [MeetingOut.model_validate(m) for m in meeting_service.list_meetings(db, q, date_from, date_to, status_, project=project)]


@router.get("/meetings/{id}", response_model=MeetingOut)
def get_meeting(meeting: MeetingDep) -> MeetingOut:
    return MeetingOut.model_validate(meeting)


@router.get("/meetings/{id}/history", response_model=HistoryContextOut | None)
def meeting_history(meeting: MeetingDep, db: DB) -> HistoryContextOut | None:
    """Past meetings of this meeting's project related to it (null when it has no project)."""
    return project_service.meeting_history_context(db, meeting)


@router.get("/meetings/{id}/memory-proposals", response_model=MemoryProposalsOut)
def memory_proposals(meeting: MeetingDep, db: DB) -> MemoryProposalsOut:
    """What this meeting's minutes would add to the project memory (nothing is saved)."""
    try:
        return memory_service.proposals(db, meeting)
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/meetings/{id}/memory-proposals", response_model=MemoryProposalsOut)
def apply_memory_proposals(meeting: MeetingDep, body: MemoryApplyIn, db: DB) -> MemoryProposalsOut:
    """User approval: accepted items become CONFIRMED project records, rejected ones are not proposed again."""
    try:
        return memory_service.apply(db, meeting, body)
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.delete("/meetings/{id}/memory-records/{record_id}", response_model=MemoryProposalsOut)
def revoke_memory_record(meeting: MeetingDep, record_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")], db: DB) -> MemoryProposalsOut:
    try:
        return memory_service.revoke(db, meeting, record_id)
    except memory_service.MemoryServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.put("/meetings/{id}/project", response_model=MeetingOut)
def set_project(meeting: MeetingDep, body: MeetingProjectUpdate, db: DB) -> MeetingOut:
    """Link the meeting to a project (or unlink with null). Action items follow the meeting."""
    try:
        return MeetingOut.model_validate(meeting_service.set_meeting_project(db, meeting, body.project_id))
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except meeting_service.ConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/meetings/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(meeting: MeetingDep, db: DB) -> Response:
    """Deletes the meeting, its DB rows and every stored file (audio, transcript, documents)."""
    try:
        meeting_service.delete_meeting(db, meeting.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/meetings/{id}/transcript", response_model=TranscriptOut | None)
def get_transcript(meeting: MeetingDep, db: DB) -> TranscriptOut | None:
    t = db.scalar(select(Transcript).where(Transcript.meeting_id == meeting.id))
    return TranscriptOut.model_validate(t) if t else None


@router.put("/meetings/{id}/speakers", response_model=MeetingOut)
def set_speakers(meeting: MeetingDep, body: SpeakerNamesUpdate, db: DB) -> MeetingOut:
    """Names diarized speakers ('화자 1' → '김민수 과장'); also updates the current minutes."""
    try:
        return MeetingOut.model_validate(meeting_service.set_speaker_names(db, meeting, body.names))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/meetings/{id}/minutes", response_model=MinutesOut | None)
def get_minutes(meeting: MeetingDep, db: DB) -> MinutesOut | None:
    return meeting_service.minutes_out(db, meeting.id)


@router.put("/meetings/{id}/minutes", response_model=MinutesOut)
def update_minutes(meeting: MeetingDep, body: MinutesUpdate, db: DB) -> MinutesOut:
    return meeting_service.save_minutes(db, meeting.id, body, edited=True)


@router.patch("/meetings/{id}/action-items/{item_id}", response_model=ActionItemOut)
def update_action_item(meeting: MeetingDep, item_id: str, body: ActionItemStatusUpdate, db: DB) -> ActionItemOut:
    try:
        return ActionItemOut.model_validate(meeting_service.update_action_status(db, meeting.id, item_id, body.status))
    except meeting_service.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/meetings/{id}/documents", response_model=list[DocumentOut])
def list_meeting_documents(meeting: MeetingDep) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in meeting.documents]


@router.get("/meetings/{id}/emails", response_model=list[EmailHistoryOut])
def list_meeting_emails(meeting: MeetingDep) -> list[EmailHistoryOut]:
    return [EmailHistoryOut.model_validate(e) for e in meeting.emails]


@router.get("/action-items", response_model=list[ActionItemWithMeeting])
def list_action_items(
    db: DB,
    status_: Annotated[Literal["OPEN", "PENDING", "IN_PROGRESS", "DONE", "COMPLETED", "DELAYED", "ON_HOLD", "CANCELLED", "UNKNOWN"] | None, Query(alias="status")] = None,
    assignee: Annotated[str | None, Query(max_length=200)] = None,
) -> list[ActionItemWithMeeting]:
    return meeting_service.list_action_items(db, status_, assignee)


@router.get("/emails", response_model=list[EmailHistoryOut])
def list_emails(db: DB) -> list[EmailHistoryOut]:
    return [EmailHistoryOut.model_validate(e) for e in db.scalars(select(EmailHistory).order_by(EmailHistory.sent_at.desc()).limit(500))]


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: DB) -> DashboardOut:
    return meeting_service.dashboard(db)
