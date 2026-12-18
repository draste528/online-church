"""Validation schemas for parishioner session analytics."""
from datetime import datetime
from typing import Annotated

from pydantic import AliasChoices, BaseModel, Field

MAX_DURATION_SECONDS = 30 * 24 * 3600
MAX_AMOUNT = 1_000_000
MAX_COUNT = 10_000


class RawSessionRecord(BaseModel):
    session_id: str = Field(..., min_length=5, max_length=64)
    started_at: datetime
    ended_at: datetime
    duration_seconds: int = Field(default=0, ge=0, le=MAX_DURATION_SECONDS)
    pages_visited: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=100)
    total_donated: float = Field(default=0.0, ge=0.0, le=MAX_AMOUNT)
    total_ordered: float = Field(default=0.0, ge=0.0, le=MAX_AMOUNT)
    # The frontend (sessionTracker.ts) and the table call it chat_questions_count.
    chat_messages_count: int = Field(
        default=0, ge=0, le=MAX_COUNT, validation_alias=AliasChoices("chat_questions_count", "chat_messages_count")
    )
    candles_lit_count: int = Field(default=0, ge=0, le=MAX_COUNT)
    language: str = Field(default="ru", max_length=10)


class SessionAnalyticsSummary(BaseModel):
    total_sessions: int
    avg_duration_seconds: float
    total_amount_collected: float
    sessions_with_payments_count: int
    conversion_rate_percent: float
    top_visited_pages: list[dict]
    total_chat_questions: int
    total_candles_lit: int