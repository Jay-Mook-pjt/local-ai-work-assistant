"""Request/response schemas. Field names match frontend/src/types/meeting.ts."""

from datetime import date, datetime
from typing import Any, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

JobStatus = Literal["PENDING", "UPLOADED", "PREPROCESSING", "TRANSCRIBING", "ANALYZING", "GENERATING", "COMPLETED", "FAILED"]
# Legacy PENDING / IN_PROGRESS / DONE plus the PHASE 8 task statuses (DONE and COMPLETED both mean finished).
ActionStatus = Literal["PENDING", "IN_PROGRESS", "DONE", "COMPLETED", "DELAYED", "ON_HOLD", "CANCELLED", "UNKNOWN"]
CLOSED_ACTION_STATUSES = ("DONE", "COMPLETED", "CANCELLED")
ACTIVE_JOB_STATUSES = ("PENDING", "PREPROCESSING", "TRANSCRIBING", "ANALYZING", "GENERATING")
UNKNOWN = "미확인"


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _clean_list(v: list[str]) -> list[str]:
    return [s.strip() for s in v if s and s.strip()]


# ---- Meetings ---------------------------------------------------------------


class MeetingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    meeting_date: date
    attendees: list[str] = Field(default_factory=list, max_length=100)
    purpose: str = Field(default="", max_length=2000)
    agenda: list[str] = Field(default_factory=list, max_length=50)
    instructions: str = Field(default="", max_length=2000)
    # PHASE 8: optional owning project (meetings without a project stay fully supported).
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("회의 제목을 입력하세요.")
        return v

    @field_validator("attendees", "agenda")
    @classmethod
    def _strip_items(cls, v: list[str]) -> list[str]:
        v = _clean_list(v)
        if any(len(s) > 300 for s in v):
            raise ValueError("항목은 300자 이내로 입력하세요.")
        return v


class AudioFileOut(ORM):
    filename: str = Field(validation_alias="original_filename")
    size_bytes: int
    duration_seconds: float | None
    mime_type: str


class ProjectRef(ORM):
    id: str
    name: str
    project_code: str
    status: str


class MeetingProjectUpdate(BaseModel):
    """Link (project id) or unlink (null) a meeting."""

    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class MeetingOut(ORM):
    id: str
    title: str
    meeting_date: date
    attendees: list[str]
    purpose: str
    agenda: list[str]
    instructions: str
    audio: AudioFileOut | None
    status: JobStatus
    latest_job_id: str | None
    speaker_names: dict[str, str] | None = None
    project_id: str | None = None
    project: ProjectRef | None = None
    created_at: datetime
    updated_at: datetime


class SpeakerNamesUpdate(BaseModel):
    """{"화자 1": "김민수 과장"}; an empty name removes the mapping."""

    names: dict[str, str] = Field(default_factory=dict, max_length=50)

    @field_validator("names")
    @classmethod
    def _clean(cls, v: dict[str, str]) -> dict[str, str]:
        out = {}
        for k, name in v.items():
            name = name.strip()
            if len(name) > 100 or "\n" in name:
                raise ValueError("화자 이름은 한 줄, 100자 이내로 입력하세요.")
            if name:
                out[k.strip()] = name
        return out


class JobOut(ORM):
    id: str
    meeting_id: str
    status: JobStatus
    llm_model: str | None = None
    retranscribe: bool | None = None
    metrics: list[dict] | None = None
    options: dict | None = None
    progress: int
    message: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class AnalyzeRequest(BaseModel):
    llm_model: str | None = Field(default=None, max_length=200)
    # Re-run speech recognition (e.g. after adding glossary terms) instead of reusing the transcript.
    retranscribe: bool = False
    # Re-analysis replaces the minutes; edited minutes are only replaced when confirmed.
    overwrite_edited: bool = False
    # PHASE 8-5 Project Memory (ignored for meetings without a project).
    use_project_history: bool = True
    include_pending_actions: bool = True
    # Restrict the referenced past meetings to these (None = choose automatically).
    history_meeting_ids: list[Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]] | None = Field(default=None, max_length=20)

    def job_options(self) -> dict:
        return {
            "use_project_history": self.use_project_history,
            "include_pending_actions": self.include_pending_actions,
            "history_meeting_ids": self.history_meeting_ids,
        }


# ---- Transcript ---------------------------------------------------------------


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    speaker: str | None = None


class TranscriptOut(ORM):
    meeting_id: str
    language: str
    model: str
    segments: list[TranscriptSegment]
    created_at: datetime


# ---- Minutes ------------------------------------------------------------------


class DiscussionItem(BaseModel):
    topic: str = Field(default="", max_length=500)
    content: str = Field(default="", max_length=5000)
    speaker: str = Field(default=UNKNOWN, max_length=200)
    timestamp: str = Field(default=UNKNOWN, max_length=20)


class Decision(BaseModel):
    content: str = Field(max_length=2000)
    evidence: str = Field(default="", max_length=2000)
    timestamp: str = Field(default=UNKNOWN, max_length=20)


class ActionItemIn(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    task: str = Field(min_length=1, max_length=2000)
    assignee: str = Field(default=UNKNOWN, max_length=200)
    deadline: str = Field(default=UNKNOWN, max_length=200)
    status: ActionStatus = "PENDING"
    evidence: str = Field(default="", max_length=2000)
    timestamp: str = Field(default=UNKNOWN, max_length=20)
    # PHASE 8-6: this task continues an earlier one (same work, not a duplicate)
    related_action_item_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    source_meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @field_validator("assignee", "deadline", "timestamp")
    @classmethod
    def _blank_is_unknown(cls, v: str) -> str:
        return v.strip() or UNKNOWN


class ActionItemOut(ORM):
    id: str
    task: str
    assignee: str
    deadline: str
    status: ActionStatus
    evidence: str
    timestamp: str
    related_action_item_id: str | None = None
    source_meeting_id: str | None = None


class MinutesUpdate(BaseModel):
    meeting_summary: str = Field(min_length=1, max_length=20000)
    discussion_items: list[DiscussionItem] = Field(default_factory=list, max_length=200)
    decisions: list[Decision] = Field(default_factory=list, max_length=200)
    action_items: list[ActionItemIn] = Field(default_factory=list, max_length=200)
    open_issues: list[str] = Field(default_factory=list, max_length=200)
    next_meeting_checks: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("open_issues", "next_meeting_checks")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return _clean_list(v)


class MinutesOut(BaseModel):
    meeting_id: str
    meeting_summary: str
    discussion_items: list[DiscussionItem]
    decisions: list[Decision]
    action_items: list[ActionItemOut]
    open_issues: list[str]
    next_meeting_checks: list[str]
    llm_model: str
    review_notes: list[str] = Field(default_factory=list)
    edited: bool
    updated_at: datetime
    # PHASE 8-5: past references the AI was given (None when no project history was used).
    historical_context: dict | None = None
    # PHASE 8-6: verified continuity with earlier meetings (AI analysis; changes need approval)
    continuity_analysis: dict | None = None


class ActionItemStatusUpdate(BaseModel):
    status: ActionStatus


class ActionItemWithMeeting(ActionItemOut):
    meeting_id: str
    meeting_title: str
    meeting_date: date


# ---- Documents / email history (written in PHASE 5) -------------------------


class DocumentOut(ORM):
    id: str
    meeting_id: str
    filename: str
    size_bytes: int
    created_at: datetime


class EmailHistoryOut(ORM):
    id: str
    meeting_id: str
    to: list[str]
    cc: list[str] = Field(default_factory=list)
    subject: str
    attachment: str | None = None
    status: Literal["SENT", "FAILED"]
    error: str | None
    sent_at: datetime


# ---- Dashboard ---------------------------------------------------------------


class ActiveJobOut(JobOut):
    meeting_title: str


class RecentDocumentOut(DocumentOut):
    meeting_title: str


class DashboardOut(BaseModel):
    total_meetings: int
    meetings_this_month: int
    processing: int
    open_action_items: int
    recent_meetings: list[MeetingOut]
    active_jobs: list[ActiveJobOut]
    recent_documents: list[RecentDocumentOut]
    recent_action_items: list[ActionItemWithMeeting]
    # PHASE K: projects, week, overdue, decisions, issues, reports, per-project progress (app.services.dashboard)
    overview: Any | None = None


# ---- Settings -----------------------------------------------------------------


class SettingsOut(BaseModel):
    llm_model: str
    llm_model_source: Literal["env", "user"]
    available_models: list[str]
    stt_model: str
    stt_language: str
    max_upload_mb: int
    smtp_configured: bool


class SettingsUpdate(BaseModel):
    llm_model: str = Field(min_length=1, max_length=200)


# ---- Glossary -----------------------------------------------------------------


class GlossaryIn(BaseModel):
    term: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    aliases: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("term", "description")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("term")
    @classmethod
    def _term_not_blank(cls, v: str) -> str:
        if not v:
            raise ValueError("용어를 입력하세요.")
        return v

    @field_validator("aliases")
    @classmethod
    def _clean_aliases(cls, v: list[str]) -> list[str]:
        v = _clean_list(v)
        if any(len(a) > 100 for a in v):
            raise ValueError("별칭은 100자 이내로 입력하세요.")
        return list(dict.fromkeys(v))


class GlossaryOut(ORM):
    id: str
    term: str
    description: str
    aliases: list[str]
    updated_at: datetime
