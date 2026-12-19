"""Request and response schemas for Knowvia AI."""
from datetime import datetime
from typing import Annotated, List, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocumentOut(BaseModel):
    id: int
    filename: str
    chunk_count: int
    page_count: int | None = None
    ocr_page_count: int | None = None
    unindexed_page_count: int | None = None

    model_config = ConfigDict(from_attributes=True)


MAX_SELECTED_DOCUMENTS = 50
DocumentId = Annotated[int, Field(strict=True, ge=1)]


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=4, ge=1, le=10)
    conversation_id: int | None = Field(default=None, ge=1)
    # null/omitted means all owned documents; an explicit empty list is invalid.
    document_ids: list[DocumentId] | None = Field(
        default=None, min_length=1, max_length=MAX_SELECTED_DOCUMENTS
    )

    @field_validator("document_ids")
    @classmethod
    def unique_ids(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("Document IDs must be unique")
        return value

    @field_validator("question", mode="before")
    @classmethod
    def trim_question(cls, value):
        return value.strip() if isinstance(value, str) else value


RetrievalMethod = Literal["semantic", "hybrid_rrf", "semantic_cross_encoder", "hybrid_rrf_cross_encoder"]


class SourceOut(BaseModel):
    document: str
    chunk_index: int
    excerpt: str
    similarity: float
    document_id: int | None = None
    page_number: int | None = Field(default=None, ge=1)
    extraction_method: Literal["pdf_text", "ocr", "text"] | None = None
    match_type: Literal["semantic", "keyword", "both"] | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None
    fusion_score: float | None = None
    reranker_score: float | None = None


class AskResponse(BaseModel):
    answer: str
    sources: List[SourceOut]
    used_llm: bool
    # Retained in the saved response JSON. Older conversations default to all.
    document_ids: list[int] | None = None
    # Optional defaults preserve compatibility with older saved turns.
    retrieval_query: str | None = None
    query_rewrite_method: Literal["direct", "llm", "heuristic"] = "direct"
    retrieval_method: RetrievalMethod = "semantic"
    conversation_id: int | None = None
    turn_id: int | None = None


class ConversationOut(BaseModel):
    id: int
    title: str
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatTurnOut(BaseModel):
    id: int
    question: str
    response: AskResponse

    model_config = ConfigDict(from_attributes=True)


class ConversationDetail(ConversationOut):
    turns: List[ChatTurnOut]
