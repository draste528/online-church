import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Item, OrderEvent, ShopOrder, ShopOrderLine
from ..security import require_roles

router = APIRouter(prefix="/api/v1/orders", tags=["Shop"])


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


@router.post("", response_model=OrderOut, status_code=201)
def create_order(order: OrderIn, db: Session = Depends(get_db)):
    """Check the cart against stock, save the order and decrease stock, all in one transaction."""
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

    new_order = ShopOrder(customer_name=order.customer_name, status="accepted", total=Decimal("0"))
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

    db.add(new_order)
    db.flush()
    db.add(OrderEvent(order_id=new_order.order_id, status="accepted", created_at=new_order.created_at))
    db.commit()
    db.refresh(new_order)
    return new_order


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted", "assembling", "ready", "completed", "cancelled"]
    note: str | None = Field(None, max_length=200)


class History(BaseModel):
    @field_serializer("at")
    def format_time(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat(timespec="microseconds")

    status: str
    at: datetime
    note: str | None


class Tracking(OrderOut):
    created_at: datetime
    history: list[History]


def details(db, order):
    events = db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.order_id).order_by(OrderEvent.event_id))
    history = [
        History(
            status=e.status, at=e.created_at if e.created_at.tzinfo else e.created_at.replace(tzinfo=UTC), note=e.note
        )
        for e in events
    ]
    start = order.created_at
    if not start.tzinfo:
        start = start.replace(tzinfo=UTC)
    if not history or history[0].status != "accepted":
        history.insert(0, History(status="accepted", at=start, note=None))
    return Tracking(**OrderOut.model_validate(order).model_dump(), created_at=start, history=history)


@router.get("/{order_id}")
def track(order_id: uuid.UUID, db: Session = Depends(get_db)) -> Tracking:
    order = db.get(ShopOrder, order_id)
    if order is None:
        raise HTTPException(404, "Unknown order")
    return details(db, order)


TRANSITIONS = {"accepted": {"assembling", "cancelled"}, "assembling": {"ready", "cancelled"}, "ready": {"completed"}}


@router.patch("/{order_id}/status", dependencies=[Depends(require_roles("admin"))])
def advance(order_id: uuid.UUID, body: Update, db: Session = Depends(get_db)) -> Tracking:
    order = db.scalar(select(ShopOrder).where(ShopOrder.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(404, "Unknown order")
    if body.status not in TRANSITIONS.get(order.status, ()):
        raise HTTPException(409, "Invalid transition")
    if body.status == "cancelled":
        quantities = {line.item_id: line.quantity for line in order.lines}
        for item in db.scalars(
            select(Item).where(Item.item_id.in_(quantities)).order_by(Item.item_id).with_for_update()
        ):
            item.stock_quantity += quantities[item.item_id]
            item.is_available = True
    order.status = body.status
    db.add(OrderEvent(order_id=order_id, status=body.status, note=body.note))
    db.flush()
    result = details(db, order)
    db.commit()
    return result
