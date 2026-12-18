"""Advanced search over the shop catalogue: all words, filters, sorting and paging (report 7/3).

GET /api/v1/search?q=свеча&category=candle&min_price=1&sort=price_asc&page=1&size=12

Every word of `q` must occur in the title or the description (case-insensitive). The same query runs on PostgreSQL
and on SQLite, so it can be tested without a database server; values are always bound parameters. Relevance puts
title matches first. The snippet is plain text: the client highlights the words, the server never sends HTML.
"""
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Item
from .responses import errors

router = APIRouter(prefix="/api/v1/search", tags=["Search"], responses=errors(503))

MAX_WORDS = 8
SNIPPET_CHARS = 160


class SearchSort(str, Enum):
    relevance = "relevance"
    price_asc = "price_asc"
    price_desc = "price_desc"
    title = "title"
    newest = "newest"


class SearchHit(BaseModel):
    item_id: uuid.UUID
    title: str
    snippet: str
    category: str
    price: float
    is_available: bool
    created_at: datetime | None


class SearchResult(BaseModel):
    total: int
    page: int
    size: int
    items: list[SearchHit]


def split_words(query: str) -> list[str]:
    """The words of the query, lower-cased, without duplicates; at most MAX_WORDS."""
    words: list[str] = []
    for word in re.split(r"\s+", query.strip().lower()):
        if word and word not in words:
            words.append(word)
    return words[:MAX_WORDS]


def make_snippet(description: str | None, words: list[str]) -> str:
    """A short plain-text piece of the description around the first matching word."""
    text = " ".join((description or "").split())
    if len(text) <= SNIPPET_CHARS:
        return text
    lower = text.lower()
    positions = [p for p in (lower.find(w) for w in words) if p >= 0]
    start = max(min(positions) - 40, 0) if positions else 0
    piece = text[start : start + SNIPPET_CHARS].strip()
    return ("…" if start else "") + piece + ("…" if start + SNIPPET_CHARS < len(text) else "")


def day_start(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=timezone.utc)


@router.get("", response_model=SearchResult)
def search(
    q: str = Query(min_length=1, max_length=100, description="Words to find in the title and the description"),
    category: str | None = Query(default=None, max_length=50),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    date_from: date | None = Query(default=None, description="Added on or after this day (UTC)"),
    date_to: date | None = Query(default=None, description="Added on or before this day (UTC)"),
    in_stock: bool = False,
    sort: SearchSort = SearchSort.relevance,
    page: int = Query(default=1, ge=1, le=10_000),
    size: int = Query(default=12, ge=1, le=50),
    db: Session = Depends(get_db),
) -> SearchResult:
    """Shop items that contain every word of `q`, with filters, sorting and paging."""
    words = split_words(q)
    if not words:
        raise HTTPException(status_code=422, detail="Введите хотя бы одно слово для поиска.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Дата «с» не может быть позже даты «по».")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="Минимальная цена не может быть больше максимальной.")

    title = func.lower(Item.title)
    description = func.lower(func.coalesce(Item.description, ""))
    conditions = [
        or_(title.contains(word, autoescape=True), description.contains(word, autoescape=True)) for word in words
    ]
    if category:
        conditions.append(Item.category == category)
    if min_price is not None:
        conditions.append(Item.price >= min_price)
    if max_price is not None:
        conditions.append(Item.price <= max_price)
    if date_from:
        conditions.append(Item.created_at >= day_start(date_from))
    if date_to:
        conditions.append(Item.created_at < day_start(date_to) + timedelta(days=1))
    if in_stock:
        conditions.append(Item.is_available.is_(True))
        conditions.append(Item.stock_quantity > 0)
    where = and_(*conditions)

    total = db.scalar(select(func.count()).select_from(Item).where(where)) or 0

    # Relevance: how many of the words occur in the title (title hits rank above description-only hits).
    title_hits = sum((case((title.contains(word, autoescape=True), 1), else_=0) for word in words), start=0)
    if sort == SearchSort.price_asc:
        order = [Item.price, Item.title]
    elif sort == SearchSort.price_desc:
        order = [Item.price.desc(), Item.title]
    elif sort == SearchSort.title:
        order = [func.lower(Item.title)]
    elif sort == SearchSort.newest:
        order = [Item.created_at.desc(), Item.title]
    else:
        order = [title_hits.desc(), Item.title]
    rows = db.scalars(select(Item).where(where).order_by(*order, Item.item_id).offset((page - 1) * size).limit(size))

    hits = [
        SearchHit(
            item_id=item.item_id,
            title=item.title,
            snippet=make_snippet(item.description, words),
            category=item.category,
            price=float(item.price),
            is_available=item.is_available,
            created_at=item.created_at,
        )
        for item in rows
    ]
    return SearchResult(total=total, page=page, size=size, items=hits)
