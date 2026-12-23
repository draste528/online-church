"""Private half-hour appointments. PostgreSQL writers lock the slot before the appointment."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from ..db import get_db
from ..models import Appointment, AppointmentSlot, BookingKey, User, active_booking, open_slot
from ..security import require_roles

router = APIRouter(prefix="/api/v1", tags=["Appointments"])
moscow = ZoneInfo("Europe/Moscow")
priest = require_roles("priest")
member = require_roles("parishioner")
participant = require_roles("priest", "parishioner")
Kind = Literal["confession", "pastoral_talk", "baptism_counseling"]


def utc(value: datetime) -> datetime:
    # SQLite drops offsets. All writes are UTC.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


class Opening(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduled_at: AwareDatetime

    @field_validator("scheduled_at", mode="before")
    @classmethod
    def timestamp(cls, value):
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("Expected RFC3339 timestamp")
        return value

    @field_validator("scheduled_at")
    @classmethod
    def normalize(cls, value):
        return utc(value)


class Booking(Opening):
    priest_id: UUID
    appointment_type: Kind


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["approved", "rejected", "completed"]


class Person(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    user_id: UUID
    first_name: str | None
    last_name: str | None


class Slot(BaseModel):
    slot_id: UUID
    scheduled_at: datetime
    is_free: bool


class Created(BaseModel):
    appointment_id: UUID
    status: Literal["requested"] = "requested"


class Details(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    appointment_id: UUID
    scheduled_at: datetime
    created_at: datetime
    appointment_type: Kind
    status: Literal["requested", "approved", "rejected", "completed"]
    priest: Person
    parishioner: Person
    normalize = field_validator("scheduled_at", "created_at")(utc)


class Page(BaseModel):
    items: list[Details]
    total: int
    limit: int
    offset: int


def conflict(code):
    raise HTTPException(409, {"code": code, "message": code})


def missing():
    raise HTTPException(404, {"code": "NOT_FOUND", "message": "Not found"})


def validate_window(day: date, start: datetime | None = None):
    now = datetime.now(UTC)
    today = now.astimezone(moscow).date()
    if not today <= day <= today + timedelta(days=60) or (
        start and (start <= now or start.minute % 30 or start.second or start.microsecond)
    ):
        loc = ["body", "scheduled_at"] if start else ["query", "date"]
        raise HTTPException(422, [{"loc": loc, "msg": "Invalid booking time", "type": "value_error"}])


def check_priest(db, uid):
    user = db.get(User, uid)
    if not user or user.is_deleted or user.role != "priest":
        missing()


def active(uid, start):
    return select(Appointment).where(Appointment.priest_id == uid, Appointment.scheduled_at == start, active_booking)


def event(db, row):
    db.flush()
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT appointment_events.record(:id,:status)"), {"id": row.appointment_id, "status": row.status}
        )


@router.get("/priests")
def priests(user: User = Depends(member), db: Session = Depends(get_db)) -> list[Person]:
    return list(
        db.scalars(
            select(User)
            .where(User.role == "priest", User.is_deleted.is_(False))
            .order_by(User.last_name.nulls_last(), User.first_name.nulls_last(), User.user_id)
        )
    )


@router.get("/appointments/slots")
def slots(
    priest_id: UUID, day: date = Query(alias="date"), user: User = Depends(participant), db: Session = Depends(get_db)
) -> list[Slot]:
    if user.role == "priest" and user.user_id != priest_id:
        missing()
    check_priest(db, priest_id)
    validate_window(day)
    start = datetime.combine(day, time.min, moscow).astimezone(UTC)
    busy = active(priest_id, AppointmentSlot.scheduled_at).exists()
    query = (
        select(AppointmentSlot, busy)
        .where(
            open_slot,
            AppointmentSlot.priest_id == priest_id,
            AppointmentSlot.scheduled_at >= start,
            AppointmentSlot.scheduled_at < start + timedelta(days=1),
            AppointmentSlot.scheduled_at > datetime.now(UTC),
        )
        .order_by(AppointmentSlot.scheduled_at)
    )
    return [
        Slot(slot_id=s.slot_id, scheduled_at=utc(s.scheduled_at), is_free=not taken)
        for s, taken in db.execute(query)
        if not taken or user.role == "priest"
    ]


@router.post("/appointments/slots", status_code=201)
def create_slot(body: Opening, user: User = Depends(priest), db: Session = Depends(get_db)) -> Slot:
    start = body.scheduled_at
    validate_window(start.astimezone(moscow).date(), start)
    row = AppointmentSlot(priest_id=user.user_id, scheduled_at=start)
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_open_slot" or (
            "UNIQUE constraint failed: appointment_slots.priest_id, appointment_slots.scheduled_at" in str(exc.orig)
        ):
            conflict("SLOT_ALREADY_EXISTS")
        raise
    return Slot(slot_id=row.slot_id, scheduled_at=utc(row.scheduled_at), is_free=True)


@router.delete("/appointments/slots/{slot_id}", status_code=204)
def close_slot(slot_id: UUID, user: User = Depends(priest), db: Session = Depends(get_db)):
    row = db.scalar(
        select(AppointmentSlot)
        .where(AppointmentSlot.slot_id == slot_id, AppointmentSlot.priest_id == user.user_id)
        .with_for_update()
    )
    if not row:
        missing()
    if row.closed:
        return
    if utc(row.scheduled_at) <= datetime.now(UTC) or db.scalar(active(user.user_id, row.scheduled_at)):
        conflict("SLOT_NOT_CLOSABLE")
    row.closed = True
    db.commit()


def lock_slot(db, uid, start):
    return db.scalar(
        select(AppointmentSlot)
        .where(AppointmentSlot.priest_id == uid, AppointmentSlot.scheduled_at == start, open_slot)
        .with_for_update()
    )


@router.post("/appointments", status_code=201)
def book(
    body: Booking, idempotency_key: UUID = Header(), user: User = Depends(member), db: Session = Depends(get_db)
) -> Created:
    uid = user.user_id
    # Serialize retries even if the request body targets a different slot.
    db.execute(select(User.user_id).where(User.user_id == uid).with_for_update())
    db.execute(delete(BookingKey).where(BookingKey.parishioner_id == uid, BookingKey.expires_at <= datetime.now(UTC)))
    prior = db.get(BookingKey, (uid, idempotency_key))
    start = body.scheduled_at
    if prior:
        old = db.get(Appointment, prior.appointment_id)
        if (old.priest_id, utc(old.scheduled_at), old.appointment_type) != (
            body.priest_id,
            start,
            body.appointment_type,
        ):
            conflict("IDEMPOTENCY_KEY_REUSED")
        return Created(appointment_id=old.appointment_id)
    check_priest(db, body.priest_id)
    slot = lock_slot(db, body.priest_id, start)
    validate_window(start.astimezone(moscow).date(), start)
    if not slot:
        if db.scalar(
            select(AppointmentSlot.slot_id).where(
                AppointmentSlot.priest_id == body.priest_id, AppointmentSlot.scheduled_at == start
            )
        ):
            conflict("SLOT_TAKEN")
        missing()
    if db.scalar(active(body.priest_id, start)):
        conflict("SLOT_TAKEN")
    row = Appointment(parishioner_id=uid, **body.model_dump())
    db.add(row)
    event(db, row)
    db.add(
        BookingKey(
            parishioner_id=uid,
            key=idempotency_key,
            appointment_id=row.appointment_id,
            expires_at=datetime.now(UTC) + timedelta(hours=24),
        )
    )
    db.commit()
    return Created(appointment_id=row.appointment_id)


@router.get("/appointments")
def appointments(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(participant),
    db: Session = Depends(get_db),
) -> Page:
    owner = Appointment.priest_id if user.role == "priest" else Appointment.parishioner_id
    query = select(Appointment).where(owner == user.user_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.options(joinedload(Appointment.priest), joinedload(Appointment.parishioner))
        .order_by(Appointment.scheduled_at.desc(), Appointment.appointment_id.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page(items=list(rows), total=total, limit=limit, offset=offset)


@router.patch("/appointments/{appointment_id}")
def change(appointment_id: UUID, body: Change, user: User = Depends(priest), db: Session = Depends(get_db)) -> Details:
    owned = (Appointment.appointment_id == appointment_id, Appointment.priest_id == user.user_id)
    start = db.scalar(select(Appointment.scheduled_at).where(*owned))
    if not start:
        missing()
    lock_slot(db, user.user_id, start)
    row = db.scalar(select(Appointment).where(*owned).with_for_update())
    if not row:
        missing()
    if row.status != body.status:
        now = datetime.now(UTC)
        allowed = (row.status == "requested" and body.status in ("approved", "rejected") and now < utc(start)) or (
            row.status == "approved" and body.status == "completed" and now >= utc(start) + timedelta(minutes=30)
        )
        if not allowed:
            conflict("INVALID_TRANSITION")
        row.status = body.status
        event(db, row)
        db.commit()
    return Details.model_validate(row)
