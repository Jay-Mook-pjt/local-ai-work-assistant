"""Reports (PHASE H)."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ReportKind = Literal["WEEKLY", "MONTHLY", "PROJECT", "MEETING", "TECH", "ISSUE", "TASK_RESULT", "CHANGE", "TEST", "DELIVERABLE", "COMPLETION"]
PersonalKind = Literal["DAILY_PERSONAL", "WEEKLY_PERSONAL"]  # role-based workspace PHASE 8 (created through /api/me/reports only)
Id = Field(pattern=r"^[0-9a-f]{32}$")


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ReportKind
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    project_ids: list[str] | None = Field(default=None, max_length=50)  # several projects (MULTI kinds); empty/None = all active
    meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    topic: str | None = Field(default=None, max_length=300)
    assignee: str | None = Field(default=None, max_length=200)
    period_start: date | None = None
    period_end: date | None = None
    title: str | None = Field(default=None, max_length=300)
    template_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")  # SI-J


class SectionIn(BaseModel):
    key: str = Field(max_length=40)
    title: str | None = Field(default=None, max_length=200)
    body: str = Field(max_length=20000)


class ReportEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[SectionIn] = Field(min_length=1, max_length=20)
    title: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=1000)
    base_version: int = Field(ge=1)


class RegenerateIn(BaseModel):
    confirm: bool = False


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: ReportKind | PersonalKind
    kind_label: str = ""
    title: str
    project_id: str | None
    project_name: str | None = None
    project_ids: list[str] | None
    meeting_id: str | None
    topic: str | None
    assignee: str | None
    period_start: date | None
    period_end: date | None
    status: Literal["DRAFT", "FINAL"]
    current_version: int
    generation: Literal["PENDING", "READY", "FAILED"]
    generation_message: str | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    finalized_at: datetime | None
    template_id: str | None = None
    template_name: str | None = None
    # PHASE 8: a personal report's owner, and what the asking user may do with this report
    owner_user_id: str | None = None
    owner_name: str | None = None
    can_edit: bool = False
    can_finalize: bool = False


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    origin: Literal["AI", "RECORDS", "USER", "RESTORE"]
    created_by: str
    note: str | None
    llm_model: str | None
    created_at: datetime


class VersionOut(VersionSummary):
    content: dict[str, Any]
    sources: list[dict[str, Any]]
    notes: list[str] | None


class ReportDetail(ReportOut):
    version: VersionOut | None = None
