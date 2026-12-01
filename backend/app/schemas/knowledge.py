"""Knowledge documents and search (PHASE F)."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TextStatus = Literal["PENDING", "EXTRACTED", "NO_TEXT", "FAILED"]


class KnowledgeDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None
    project_name: str | None = None
    meeting_id: str | None
    meeting_title: str | None = None
    title: str
    original_filename: str
    file_type: str
    size_bytes: int
    page_count: int | None
    text_status: TextStatus
    status_message: str | None
    chunk_count: int
    char_count: int
    uploaded_by: str | None
    uploaded_at: datetime
    indexed_at: datetime | None
    # role-based workspace PHASE 6
    category: str | None = None
    verified_by: str | None = None
    verified_at: datetime | None = None
    can_verify: bool = False  # knowledge.verify in the project and not the uploader


class KnowledgeChunkOut(BaseModel):
    id: str
    position: int
    location: dict[str, Any]
    location_label: str
    text: str


class KnowledgeDocumentDetail(KnowledgeDocumentOut):
    chunks: list[KnowledgeChunkOut] = []


class KnowledgeDocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)
    project_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    meeting_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    category: Literal["DEV_GUIDE", "API_SPEC", "DESIGN", "INCIDENT", "OPERATION", "OTHER"] | None = None


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verified: bool


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    query: str = Field(min_length=1, max_length=300)
    kinds: list[Literal["MEETING", "DOCUMENT"]] = Field(default_factory=lambda: ["MEETING", "DOCUMENT"], min_length=1)
    date_from: date | None = None
    date_to: date | None = None
    document_ids: list[str] | None = Field(default=None, max_length=200)
    limit: int = Field(default=20, ge=1, le=50)
    file_types: list[Literal["pdf", "docx", "xlsx", "pptx", "txt", "md"]] | None = Field(default=None, max_length=6)  # PI-6


class DocumentSearchHit(BaseModel):
    document_id: str
    document_title: str
    file_type: str
    chunk_id: str
    location: dict[str, Any]
    location_label: str
    snippet: str
    text: str
    matched: list[str]
    score: float
    relative: float  # 0..1 against the best document hit
    match: Literal["LEXICAL", "SEMANTIC"] = "LEXICAL"  # PI-6
    similarity: float | None = None


class MeetingSearchHitOut(BaseModel):
    meeting_id: str
    meeting_title: str
    meeting_date: date
    source_type: str
    source_label: str
    source_record_id: str
    timestamp: str
    snippet: str
    matched: list[str]
    score: float
    relative: float
    match: Literal["LEXICAL", "SEMANTIC"] = "LEXICAL"
    similarity: float | None = None


class SearchOut(BaseModel):
    project_id: str
    query_words: list[str]
    documents: list[DocumentSearchHit]
    meetings: list[MeetingSearchHitOut]
    searched_documents: int  # chunks in this project
    searched_meetings: int
    note: str | None = None
    semantic: Literal["OFF", "ON", "UNAVAILABLE"] = "OFF"
