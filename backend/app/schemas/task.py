"""Tasks / decisions / issues across projects (PHASE E)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DisplayStatus = Literal["TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"]
Priority = Literal["LOW", "MEDIUM", "HIGH", "URGENT"]


class ProjectBrief(BaseModel):
    id: str
    name: str
    project_code: str


class DuplicateRef(BaseModel):
    id: str
    task: str
    meeting_id: str
    meeting_title: str
    meeting_date: date


class TaskOut(BaseModel):
    id: str
    task: str
    task_description: str | None = None
    assignee: str
    deadline: str  # words spoken in the meeting
    due_date: date | None = None  # a date set/confirmed by the user
    start_date: date | None = None
    priority: Priority | None = None
    status: str  # stored value
    display_status: DisplayStatus
    is_overdue: bool
    blocked_reason: str | None = None
    evidence: str
    timestamp: str
    meeting_id: str
    meeting_title: str
    meeting_date: date
    project: ProjectBrief | None = None
    related_action_item_id: str | None = None
    source_meeting_id: str | None = None
    edited_by_user: bool = False
    updated_at: datetime | None = None
    # role-based workspace PHASE 4: the account behind `assignee` (ACCOUNT = linked by a PM/PL, NAME = unique member name match)
    assignee_user_id: str | None = None
    assignee_account: str | None = None
    assignee_link: Literal["ACCOUNT", "NAME"] | None = None
    possible_duplicates: list[DuplicateRef] = Field(default_factory=list)
    repeated_meetings: int | None = None  # PI-4: talked about unfinished in this many meetings (rule check)


class TaskUpdate(BaseModel):
    """Only the fields sent are changed. Each change is kept in the task's history."""

    status: DisplayStatus | None = None
    assignee: str | None = Field(default=None, min_length=1, max_length=200)
    due_date: date | None = None
    start_date: date | None = None
    priority: Priority | None = None
    blocked_reason: str | None = Field(default=None, max_length=2000)
    assignee_user_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")  # PHASE 4: link to a project member (task.edit only)
    clear: list[Literal["due_date", "start_date", "priority", "blocked_reason", "assignee_user_id"]] = Field(default_factory=list, max_length=5)

    @field_validator("assignee")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if v is not None else v

    @model_validator(mode="after")
    def _dates(self) -> "TaskUpdate":
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("마감일은 시작일보다 빠를 수 없습니다.")
        return self


class TaskHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    field: str
    old_value: str | None
    new_value: str | None
    changed_by: str
    source: str
    evidence: str | None
    created_at: datetime


class DecisionRow(BaseModel):
    kind: Literal["CONFIRMED", "RECORDED"]  # project record approved by the user | line in a meeting's minutes (AI draft)
    id: str
    content: str
    status: str  # ACTIVE/CHANGED/CANCELLED/ON_HOLD for confirmed; RECORDED for minutes lines
    evidence: str
    timestamp: str
    meeting_id: str | None
    meeting_title: str | None
    meeting_date: date | None
    project: ProjectBrief | None = None
    previous: str | None = None  # content it replaced
    replaced_by: str | None = None  # content that replaced it
    certainty: str | None = None  # PI-5: CONFIRMED | PROPOSED | DEFERRED | UNKNOWN (wording rules / approval / user / AI suggestion)
    certainty_by: str | None = None
    thread_id: str | None = None
    thread_state: str | None = None


class IssueRow(BaseModel):
    kind: Literal["CONFIRMED", "OPEN_ISSUE", "NEXT_CHECK"]
    id: str
    content: str
    status: str
    severity: str | None = None
    meeting_id: str | None
    meeting_title: str | None
    meeting_date: date | None
    project: ProjectBrief | None = None


class TaskMentionOut(BaseModel):
    action_item_id: str
    meeting_id: str
    meeting_title: str
    meeting_date: date | None
    kind: str
    status_text: str | None
    evidence: str | None
    timestamp: str | None


class TaskChainItem(BaseModel):
    id: str
    task: str
    assignee: str
    deadline: str
    due_date: date | None
    status: str
    meeting_id: str
    meeting_title: str
    meeting_date: date
    timestamp: str
    current: bool


class TaskChainHistory(BaseModel):
    action_item_id: str
    field: str
    old_value: str | None
    new_value: str | None
    changed_by: str
    source: str
    evidence: str | None
    created_at: datetime


class TaskFindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    meeting_id: str
    finding_type: str
    aspect: str
    subject: str
    before: str | None
    after: str | None
    evidence: str | None
    origin: str
    review_status: str
    note: str | None


class TaskTimelineOut(BaseModel):
    task_id: str
    chain: list[TaskChainItem]
    mentions: list[TaskMentionOut]
    history: list[TaskChainHistory]
    findings: list[TaskFindingOut]
    meetings_mentioned: int
    completed: bool
