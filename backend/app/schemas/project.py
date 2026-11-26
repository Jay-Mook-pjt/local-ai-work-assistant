"""Project management schemas (PHASE 8). Field names match frontend/src/types/project.ts."""

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ProjectStatus = Literal["PLANNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED", "ARCHIVED"]
PROJECT_STATUSES: tuple[str, ...] = ProjectStatus.__args__  # type: ignore[attr-defined]
# Project-level task statuses. Legacy meeting statuses (PENDING / IN_PROGRESS / DONE) stay valid.
TaskStatus = Literal["PENDING", "IN_PROGRESS", "COMPLETED", "DELAYED", "ON_HOLD", "CANCELLED", "UNKNOWN", "DONE"]
from app.schemas.meeting import CLOSED_ACTION_STATUSES as CLOSED_TASK_STATUSES  # noqa: E402
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$")


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    project_code: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=5000)
    customer_name: str = Field(default="", max_length=200)
    manager: str = Field(default="", max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    status: ProjectStatus = "PLANNED"
    keywords: list[str] = Field(default_factory=list, max_length=30)
    goal: str = Field(default="", max_length=2000)
    memo: str = Field(default="", max_length=20000)
    scope: str | None = Field(default=None, max_length=20000)  # SI-C: scope of work (kept when not sent)

    @field_validator("scope")
    @classmethod
    def _scope(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("name", "description", "customer_name", "manager", "goal", "memo")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        if not v:
            raise ValueError("프로젝트명을 입력하세요.")
        return v

    @field_validator("project_code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.strip()
        if not CODE_RE.match(v):
            raise ValueError("프로젝트 코드는 영문·숫자로 시작하고 영문·숫자·-·_만 사용할 수 있습니다 (50자 이내).")
        return v

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for k in v:
            k = k.strip()
            if len(k) > 50 or "\n" in k:
                raise ValueError("키워드는 한 줄, 50자 이내로 입력하세요.")
            if k and k.lower() not in {x.lower() for x in out}:
                out.append(k)
        return out

    @model_validator(mode="after")
    def _dates(self) -> "ProjectIn":
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("종료 예정일은 시작일보다 빠를 수 없습니다.")
        return self


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_code: str
    name: str
    description: str
    customer_name: str
    manager: str
    start_date: date | None
    end_date: date | None
    status: ProjectStatus
    keywords: list[str]
    goal: str | None = ""
    memo: str | None = ""
    scope: str | None = None
    closed_at: datetime | None = None
    closing_note: str | None = None
    created_at: datetime
    updated_at: datetime
    # Aggregates (scoped to this project's meetings only)
    meeting_count: int = 0
    open_action_count: int = 0
    last_meeting_date: date | None = None


class ProjectDeletePreview(BaseModel):
    """What deleting the project would do. Meetings are never deleted, only unlinked."""

    project_id: str
    project_code: str
    meetings_unlinked: int
    action_items_unlinked: int
    decisions_deleted: int
    issues_deleted: int
    relations_deleted: int
    memories_deleted: int
    documents_unlinked: int = 0  # uploaded work documents (kept, project link removed)
    # SI-E: a project with requirements / change requests cannot be deleted (keep it archived instead)
    blocked_reason: str | None = None
    confirm_with: str = Field(description="Send this value as ?confirm_code= to delete")


class ProjectDeleteResult(BaseModel):
    deleted: bool
    meetings_unlinked: int


# ---- Project detail tabs (PHASE 8-2) ----------------------------------------------
# "recorded" = written in the minutes of a meeting linked to this project (AI draft, user-reviewable);
# "confirmed" = project records the user approved (review_status CONFIRMED).


class SourceMeeting(BaseModel):
    meeting_id: str
    meeting_title: str
    meeting_date: date


class RecordedDecision(SourceMeeting):
    content: str
    evidence: str
    timestamp: str


class RecordedIssue(SourceMeeting):
    content: str
    kind: Literal["open_issue", "next_meeting_check"]


class ProjectDecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    meeting_id: str | None
    decision_content: str
    decision_date: date | None
    status: str
    source_timestamp: str
    evidence: str
    previous_decision_id: str | None
    review_status: str
    created_at: datetime
    meeting_title: str | None = None
    meeting_date: date | None = None


class ProjectIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    meeting_id: str | None
    issue_title: str
    issue_description: str
    severity: str
    status: str
    assignee: str
    source_timestamp: str
    evidence: str
    review_status: str
    created_at: datetime
    meeting_title: str | None = None
    meeting_date: date | None = None


class ProjectMemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    memory_type: str
    memory_content: str
    source_meeting_id: str | None
    source_record_id: str | None
    importance: int
    review_status: str
    created_at: datetime
    meeting_title: str | None = None
    meeting_date: date | None = None


class ProjectDecisionsOut(BaseModel):
    confirmed: list[ProjectDecisionOut]
    recorded: list[RecordedDecision]


class ProjectIssuesOut(BaseModel):
    confirmed: list[ProjectIssueOut]
    recorded: list[RecordedIssue]


class ProjectActionItemOut(SourceMeeting):
    id: str
    task: str
    assignee: str
    deadline: str
    status: str
    evidence: str
    timestamp: str


# ---- Past-meeting search (PHASE 8-4) -------------------------------------------------


class HistorySearchIn(BaseModel):
    """What the new meeting is about. Everything optional; agenda matters most."""

    title: str = Field(default="", max_length=200)
    agenda: list[str] = Field(default_factory=list, max_length=50)
    purpose: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=2000)
    meeting_date: date | None = None  # only meetings on/before this date are "past"
    exclude_meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    date_from: date | None = None
    max_meetings: int = Field(default=5, ge=1, le=20)


class PastMeetingRef(SourceMeeting):
    score: float
    relevance_reason: str
    matched_terms: list[str]
    open_action_count: int
    related_decision_count: int


class PastReference(SourceMeeting):
    """One cited record of an earlier meeting (spec §7 reference fields)."""

    source_type: str
    source_record_id: str
    relevance_reason: str
    text: str
    timestamp: str
    score: float
    assignee: str | None = None
    deadline: str | None = None
    status: str | None = None
    evidence: str | None = None


class HistoryContextOut(BaseModel):
    project_id: str
    query_terms: list[str]
    searched_meetings: int
    related_meetings: list[PastMeetingRef]
    evidence: list[PastReference]
    pending_action_items: list[PastReference]
    previous_decisions: list[PastReference]
    related_issues: list[PastReference]


# ---- Project memory proposals (PHASE 8-5) ---------------------------------------------

MemoryKind = Literal["DECISION", "ISSUE", "SUMMARY", "TASK_STATUS", "DECISION_CHANGE", "ISSUE_STATUS", "TASK_ASSIGNEE", "TASK_DUE"]


class SimilarRecord(SourceMeeting):
    record_id: str
    content: str


class MemoryProposal(BaseModel):
    key: str
    kind: MemoryKind
    content: str
    evidence: str
    timestamp: str
    # Confirmed records of other meetings that look the same (possible duplicate)
    similar_confirmed: list[SimilarRecord] = Field(default_factory=list)
    # PHASE 8-6 change proposals: what changes in an EARLIER meeting's record (before → after)
    target: SimilarRecord | None = None
    before: str | None = None
    after: str | None = None
    editable: bool = True


class MemoryRecord(BaseModel):
    id: str
    kind: MemoryKind
    content: str
    review_status: str
    created_at: datetime


class MemoryProposalsOut(BaseModel):
    meeting_id: str
    project_id: str
    has_minutes: bool
    proposals: list[MemoryProposal]
    confirmed: list[MemoryRecord]


class MemoryApplyItem(BaseModel):
    key: str = Field(pattern=r"^[0-9a-f]{20}$")
    action: Literal["accept", "reject"]
    content: str | None = Field(default=None, max_length=5000)  # user's wording when accepting


class MemoryApplyIn(BaseModel):
    items: list[MemoryApplyItem] = Field(min_length=1, max_length=200)


class ProjectExportOut(SourceMeeting):
    """A generated minutes document (DOCX) of one of the project's meetings."""

    id: str
    filename: str
    size_bytes: int
    created_at: datetime
