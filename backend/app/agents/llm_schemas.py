"""JSON schemas the LLM must produce (passed to Ollama as `format`)."""

from typing import Literal

from pydantic import BaseModel, Field


class LLMDiscussion(BaseModel):
    topic: str
    content: str
    speaker: str = "미확인"
    timestamp: str = "미확인"


class LLMDecision(BaseModel):
    content: str
    evidence: str
    timestamp: str


class LLMAction(BaseModel):
    task: str
    assignee: str
    deadline: str
    evidence: str
    timestamp: str


class ChunkAnalysis(BaseModel):
    discussion_items: list[LLMDiscussion] = Field(default_factory=list, max_length=40)
    decisions: list[LLMDecision] = Field(default_factory=list, max_length=40)
    action_items: list[LLMAction] = Field(default_factory=list, max_length=60)
    open_issues: list[str] = Field(default_factory=list, max_length=40)
    next_meeting_checks: list[str] = Field(default_factory=list, max_length=40)


class FinalMinutes(ChunkAnalysis):
    meeting_summary: str


# ---- PHASE 8-6: continuity with earlier meetings (only when past records are given) ----------


class LLMActionUpdate(BaseModel):
    ref: str  # "P3": an earlier task from <past_records>
    status: Literal["COMPLETED", "IN_PROGRESS", "DELAYED", "ON_HOLD", "CANCELLED"]
    evidence: str  # quote from THIS meeting's transcript
    timestamp: str
    note: str = ""


class LLMDecisionChange(BaseModel):
    ref: str  # an earlier decision
    change: Literal["REAFFIRMED", "CHANGED", "CANCELLED", "ON_HOLD"]
    new_content: str = ""  # what was decided now (CHANGED)
    evidence: str
    timestamp: str


class LLMIssueUpdate(BaseModel):
    ref: str  # an earlier open issue
    status: Literal["RESOLVED", "IN_PROGRESS", "UNRESOLVED"]
    evidence: str
    timestamp: str


class LLMContinuity(BaseModel):
    action_updates: list[LLMActionUpdate] = Field(default_factory=list, max_length=40)
    decision_changes: list[LLMDecisionChange] = Field(default_factory=list, max_length=40)
    issue_updates: list[LLMIssueUpdate] = Field(default_factory=list, max_length=40)
    next_meeting_agenda: list[str] = Field(default_factory=list, max_length=10)


class FinalMinutesWithContinuity(FinalMinutes):
    continuity: LLMContinuity = Field(default_factory=LLMContinuity)
