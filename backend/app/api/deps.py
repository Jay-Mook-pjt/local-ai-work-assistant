from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from sqlalchemy.orm import Session

from app.core import access
from app.db.session import get_db
from app.models import Meeting
from app.services import meeting_service

DB = Annotated[Session, Depends(get_db)]
# Server-generated ids are 32 hex chars; rejecting anything else early also
# keeps ids safe to use in storage paths.
MeetingId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
MEETING_NOT_FOUND = "회의를 찾을 수 없습니다."


def check_meeting(db: Session, request: Request, meeting: Meeting, perm: str) -> None:
    """SI-K: a meeting in a project → the permission there (deleting: also its registrant);
    a meeting without a project → its registrant and ADMIN only."""
    access.require_on(db, request, perm, meeting.project_id, meeting.created_by, owner_too=perm == "meeting.delete",
                      not_found=MEETING_NOT_FOUND, target=("meeting", meeting.id))


def _meeting_dep(perm: str):
    def load(db: DB, id: MeetingId, request: Request) -> Meeting:  # noqa: A002 - the path parameter is called id
        try:
            m = meeting_service.get_meeting(db, id)
        except meeting_service.NotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        check_meeting(db, request, m, perm)
        return m

    return load


load_meeting = _meeting_dep("project.view")
MeetingDep = Annotated[Meeting, Depends(load_meeting)]  # may see it
MeetingEdit = Annotated[Meeting, Depends(_meeting_dep("meeting.edit"))]
MeetingDelete = Annotated[Meeting, Depends(_meeting_dep("meeting.delete"))]
MeetingMemory = Annotated[Meeting, Depends(_meeting_dep("memory.decide"))]
MeetingMail = Annotated[Meeting, Depends(_meeting_dep("mail.send"))]
