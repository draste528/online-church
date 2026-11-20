"""Shop orders: checkout and order tracking (status, history).

Flow: accepted -> assembling -> ready -> completed; cancelled only from accepted or assembling.
Every status change is a row in shop_order_events; cancelling returns the items to stock.
"""
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..core.security import get_optional_user, require_role
from ..db import get_db
from ..models import Item, ShopOrder, ShopOrderEvent, ShopOrderLine, User

router = APIRouter(prefix="/api/v1/orders", tags=["Shop"])
log = logging.getLogger(__name__)


class OrderStatus(StrEnum):
    ACCEPTED = "accepted"
    ASSEMBLING = "assembling"
    READY = "ready"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


# completed and cancelled are final: no transitions out of them.
ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.ACCEPTED: frozenset({OrderStatus.ASSEMBLING, OrderStatus.CANCELLED}),
    OrderStatus.ASSEMBLING: frozenset({OrderStatus.READY, OrderStatus.CANCELLED}),
    OrderStatus.READY: frozenset({OrderStatus.COMPLETED}),
    OrderStatus.COMPLETED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

NOTE_MAX_LENGTH = 200


class OrderLineIn(BaseModel):
    item_id: uuid.UUID
    quantity: int = Field(ge=1, le=99)


class OrderIn(BaseModel):
    lines: list[OrderLineIn] = Field(min_length=1, max_length=50)
    customer_name: str | None = Field(default=None, max_length=80)


class OrderLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: uuid.UUID
    title: str
    quantity: int
    unit_price: float
    line_total: float


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: uuid.UUID
    status: str
    lines: list[OrderLineOut]
    total: float


class OrderEventOut(BaseModel):
    status: OrderStatus
    at: datetime
    note: str | None


class OrderDetailsOut(BaseModel):
    order_id: uuid.UUID
    status: OrderStatus
    created_at: datetime
    total: float
    lines: list[OrderLineOut]
    history: list[OrderEventOut]


class StatusChangeIn(BaseModel):
    status: OrderStatus
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)


def _as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; they are UTC. Without an offset a browser would read them as local time."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _details(order: ShopOrder) -> OrderDetailsOut:
    return OrderDetailsOut(
        order_id=order.order_id,
        status=order.status,
        created_at=_as_utc(order.created_at),
        total=float(order.total),
        lines=[OrderLineOut.model_validate(line) for line in order.lines],
        history=[OrderEventOut(status=e.status, at=_as_utc(e.created_at), note=e.note) for e in order.events],
    )


def _load_order(db: Session, order_id: uuid.UUID, for_update: bool = False) -> ShopOrder:
    order = db.get(
        ShopOrder,
        order_id,
        options=[selectinload(ShopOrder.lines), selectinload(ShopOrder.events)],
        with_for_update=for_update,
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден.")
    return order


@router.post("", response_model=OrderOut, status_code=201)
def create_order(order: OrderIn, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
    """Check the cart against stock, save the order and decrease stock, all in one transaction.
    Guests may order; with a Bearer token the order is linked to the user."""
    quantities: dict[uuid.UUID, int] = {}
    for line in order.lines:  # merge duplicate lines
        quantities[line.item_id] = quantities.get(line.item_id, 0) + line.quantity

    # Lock the rows in a stable order so that concurrent checkouts cannot oversell or deadlock.
    items = {
        item.item_id: item
        for item in db.scalars(
            select(Item).where(Item.item_id.in_(quantities)).order_by(Item.item_id).with_for_update()
        )
    }
    for item_id, quantity in quantities.items():
        item = items.get(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Item not found: {item_id}")
        if not item.is_available or quantity > item.stock_quantity:
            raise HTTPException(status_code=409, detail=f"Not enough stock: {item_id}")

    new_order = ShopOrder(
        user_id=user.user_id if user else None,
        customer_name=order.customer_name,
        status=OrderStatus.ACCEPTED,
        total=Decimal("0"),
    )
    for item_id, quantity in quantities.items():
        item = items[item_id]
        line_total = item.price * quantity
        new_order.lines.append(
            ShopOrderLine(
                item_id=item_id, title=item.title, quantity=quantity, unit_price=item.price, line_total=line_total
            )
        )
        new_order.total += line_total
        item.stock_quantity -= quantity
        if item.stock_quantity == 0:
            item.is_available = False
    new_order.events.append(ShopOrderEvent(status=OrderStatus.ACCEPTED))

    db.add(new_order)
    db.commit()
    db.refresh(new_order)
    log.info(
        "Order created: id=%s lines=%d total=%s user=%s",
        new_order.order_id,
        len(new_order.lines),
        new_order.total,
        new_order.user_id or "-",
    )
    return new_order


@router.get("/{order_id}", response_model=OrderDetailsOut)
def get_order(order_id: uuid.UUID, db: Session = Depends(get_db)):
    """Order with its lines and status history (oldest event first)."""
    return _details(_load_order(db, order_id))


@router.patch("/{order_id}/status", response_model=OrderDetailsOut)
def change_order_status(
    order_id: uuid.UUID,
    change: StatusChangeIn,
    db: Session = Depends(get_db),
    staff: User = Depends(require_role("admin", "priest")),
):
    """Admin or priest only. Move the order to the next status; cancelling returns its items to stock
    in the same transaction."""
    # The row lock serialises concurrent changes: two cancels cannot both return the stock.
    order = _load_order(db, order_id, for_update=True)
    current = OrderStatus(order.status)
    if change.status not in ALLOWED_TRANSITIONS[current]:
        log.info("Order status change rejected: id=%s %s -> %s", order_id, current, change.status)
        raise HTTPException(
            status_code=409, detail=f"Нельзя перевести заказ из статуса «{current}» в «{change.status}»."
        )

    if change.status == OrderStatus.CANCELLED:
        quantities: dict[uuid.UUID, int] = {}
        for line in order.lines:
            quantities[line.item_id] = quantities.get(line.item_id, 0) + line.quantity
        # Same lock order as create_order, so a cancel and a checkout cannot deadlock.
        for item in db.scalars(
            select(Item).where(Item.item_id.in_(quantities)).order_by(Item.item_id).with_for_update()
        ):
            item.stock_quantity += quantities[item.item_id]
            item.is_available = True

    order.status = change.status
    order.events.append(ShopOrderEvent(status=change.status, note=change.note))
    db.commit()
    log.info("Order status changed: id=%s %s -> %s by user=%s", order_id, current, change.status, staff.user_id)
    return _details(order)
