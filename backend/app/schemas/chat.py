"""Personal AI chat (PHASE G)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ChatSessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    title: str | None = Field(default=None, max_length=200)


class ChatSessionUpdate(ChatSessionIn):
    pass


class ChatSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None
    project_name: str | None = None
    title: str
    created_at: datetime
    updated_at: datetime
    context_type: str | None = None  # PHASE 5: started from a work item's AI panel
    context_id: str | None = None


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    status: str
    mode: str | None
    intent: str | None
    scope: dict[str, Any] | None
    sources: list[dict[str, Any]] | None
    general_knowledge: str | None
    insufficient: bool
    notes: list[str] | None
    llm_model: str | None
    seconds: float | None
    created_at: datetime
    finished_at: datetime | None


class ChatSessionDetail(ChatSessionOut):
    messages: list[ChatMessageOut] = []


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=2000)


class AskOut(BaseModel):
    question: ChatMessageOut
    answer: ChatMessageOut
