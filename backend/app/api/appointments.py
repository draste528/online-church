"""Booking a meeting with a priest: slots, requests and their status (SCRUM-24, contract SCRUM-37).

Flow: requested -> approved | rejected (before the meeting starts); approved -> completed (after it has ended).
Times are stored in UTC; a "day" in the API is a Moscow day. Conflicts answer 409 with {"code", "message"}.
"""
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import exists, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..core.security import require_role, utcnow
from ..db import get_db
from ..models import Appointment, AppointmentSlot, User
from .auth import field_error
from .responses import errors

router = APIRouter(prefix="/api/v1", tags=["Appointments"], responses=errors(401, 503))
log = logging.getLogger(__name__)

MOSCOW = timezone(timedelta(hours=3))
SLOT_LENGTH = timedelta(minutes=30)
BOOKING_DAYS = 60  # how far ahead a priest may open slots; the frontend limits its date picker to the same

AppointmentType = Literal["confession", "pastoral_talk", "baptism_counseling"]
AppointmentStatus = Literal["requested", "approved", "rejected", "completed"]


def _to_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(timezone.utc)
    except OverflowError:  # year 1 or 9999 with an offset
        raise ValueError("Недопустимая дата.") from None


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]  # an offset is required, a naive time is 422


class PersonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    first_name: str | None
    last_name: str | None


class SlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unknown field is a client bug: 422, not silence
    scheduled_at: UtcDatetime


class SlotOut(BaseModel):
    slot_id: uuid.UUID
    scheduled_at: datetime
    is_free: bool


class AppointmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unknown field is a client bug: 422, not silence
    priest_id: uuid.UUID
    scheduled_at: UtcDatetime
    appointment_type: AppointmentType
    notes: str | None = Field(default=None, max_length=1000)


class AppointmentCreated(BaseModel):
    appointment_id: uuid.UUID
    status: Literal["requested"] = "requested"


class AppointmentOut(BaseModel):
    appointment_id: uuid.UUID
    scheduled_at: datetime
    created_at: datetime
    appointment_type: AppointmentType
    status: AppointmentStatus
    notes: str | None
    priest: PersonOut
    parishioner: PersonOut


class AppointmentPage(BaseModel):
    items: list[AppointmentOut]
    total: int
    limit: int
    offset: int


class AppointmentStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unknown field is a client bug: 422, not silence
    status: Literal["approved", "rejected", "completed"]


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


def _not_found(message: str) -> HTTPException:
    return HTTPException(status_code=404, detail=message)


def _appointment_out(item: Appointment) -> AppointmentOut:
    return AppointmentOut(
        appointment_id=item.appointment_id,
        scheduled_at=item.scheduled_at,
        created_at=item.created_at,
        appointment_type=item.appointment_type,
        status=item.status,
        notes=item.notes,
        priest=PersonOut.model_validate(item.priest),
        parishioner=PersonOut.model_validate(item.parishioner),
    )


def _slot_taken():
    """SQL condition on AppointmentSlot: a request that is not rejected holds the slot."""
    return exists().where(
        Appointment.priest_id == AppointmentSlot.priest_id,
        Appointment.scheduled_at == AppointmentSlot.scheduled_at,
        Appointment.status != "rejected",
    )


def _record_event(db: Session, appointment_id: uuid.UUID, event: AppointmentStatus) -> None:
    """Journal for the weekly report, in the caller's transaction (docs/appointment-analytics.md).
    It lives in PostgreSQL only (analytics/sql/06_appointment_metrics.sql); SQLite is for local runs and tests."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT appointment_events.record(:id, :event)"), {"id": appointment_id, "event": event})


@router.get("/priests", response_model=list[PersonOut])
def list_priests(db: Session = Depends(get_db), _: User = Depends(require_role("parishioner"))):
    """Priests a parishioner can book; priests and admins have no use for the list."""
    return db.scalars(
        select(User)
        .where(User.role == "priest", User.is_deleted.is_(False))
        .order_by(User.last_name, User.first_name, User.user_id)
    ).all()


@router.get("/appointments/slots", response_model=list[SlotOut])
def list_slots(
    priest_id: uuid.UUID,
    day: Annotated[date, Query(alias="date", description="Moscow day, YYYY-MM-DD")],
    db: Session = Depends(get_db),
    user: User = Depends(require_role("parishioner", "priest")),
):
    """Slots of a priest on a Moscow day. The priest sees all of their own slots, everyone else only those
    that can still be booked."""
    if not date(2000, 1, 1) <= day <= date(2100, 1, 1):
        raise HTTPException(
            status_code=422, detail=[{"loc": ["query", "date"], "msg": "Недопустимая дата.", "type": "value_error"}]
        )
    start = datetime.combine(day, time(), MOSCOW).astimezone(timezone.utc)
    taken = _slot_taken()
    query = (
        select(AppointmentSlot, taken)
        .join(User, User.user_id == AppointmentSlot.priest_id)
        .where(
            AppointmentSlot.priest_id == priest_id,
            AppointmentSlot.scheduled_at >= start,
            AppointmentSlot.scheduled_at < start + timedelta(days=1),
            User.role == "priest",
            User.is_deleted.is_(False),
        )
        .order_by(AppointmentSlot.scheduled_at)
    )
    if user.user_id != priest_id:
        query = query.where(~taken, AppointmentSlot.scheduled_at > utcnow())
    return [
        SlotOut(slot_id=slot.slot_id, scheduled_at=slot.scheduled_at, is_free=not is_taken)
        for slot, is_taken in db.execute(query)
    ]


@router.post("/appointments/slots", response_model=SlotOut, status_code=201, responses=errors(403, 409))
def open_slot(payload: SlotIn, db: Session = Depends(get_db), priest: User = Depends(require_role("priest"))):
    """Priest only. Open a half-hour slot (hh:00 or hh:30) in the future, at most BOOKING_DAYS days ahead."""
    now = utcnow()
    last_day = now.astimezone(MOSCOW).date() + timedelta(days=BOOKING_DAYS)
    starts_at = payload.scheduled_at
    if not now < starts_at < datetime.combine(last_day + timedelta(days=1), time(), MOSCOW):
        raise field_error("scheduled_at", f"Выберите будущее время не дальше {BOOKING_DAYS} дней.")
    if starts_at.minute % 30 or starts_at.second or starts_at.microsecond:
        raise field_error("scheduled_at", "Слот начинается в начале часа или в половине.")

    slot = AppointmentSlot(priest_id=priest.user_id, scheduled_at=starts_at)
    db.add(slot)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("SLOT_ALREADY_EXISTS", "Такой слот уже открыт.") from None
    log.info("Appointment slot opened: id=%s priest=%s", slot.slot_id, slot.priest_id)
    return SlotOut(slot_id=slot.slot_id, scheduled_at=starts_at, is_free=True)


@router.delete("/appointments/slots/{slot_id}", status_code=204, responses=errors(403, 404, 409))
def close_slot(slot_id: uuid.UUID, db: Session = Depends(get_db), priest: User = Depends(require_role("priest"))):
    """Priest only. Close one's own free slot; somebody else's slot is 404."""
    slot = db.scalar(
        select(AppointmentSlot)
        .where(AppointmentSlot.slot_id == slot_id, AppointmentSlot.priest_id == priest.user_id)
        .with_for_update()
    )
    if slot is None:
        raise _not_found("Слот не найден.")
    if db.scalar(select(_slot_taken()).select_from(AppointmentSlot).where(AppointmentSlot.slot_id == slot_id)):
        raise _conflict("SLOT_NOT_CLOSABLE", "На это время уже есть запись.")
    db.delete(slot)
    db.commit()
    log.info("Appointment slot closed: id=%s priest=%s", slot_id, priest.user_id)


@router.post("/appointments", response_model=AppointmentCreated, status_code=201, responses=errors(403, 404, 409))
def create_appointment(
    payload: AppointmentIn,
    idempotency_key: Annotated[uuid.UUID, Header(description="A new UUID per booking; the same one on a retry")],
    db: Session = Depends(get_db),
    user: User = Depends(require_role("parishioner")),
):
    """Parishioner with a verified email only. Book an open slot. Repeating the request with the same
    Idempotency-Key returns the first result and books nothing; the same key with another body is 409."""
    if not user.email_verified:
        raise HTTPException(
            status_code=403, detail={"code": "EMAIL_NOT_VERIFIED", "message": "Сначала подтвердите email."}
        )
    # The row lock serialises bookings of one slot. A repeat sent in parallel waits here for the first request,
    # so the key is looked up only after the lock.
    slot = db.scalar(
        select(AppointmentSlot)
        .join(User, User.user_id == AppointmentSlot.priest_id)
        .where(
            AppointmentSlot.priest_id == payload.priest_id,
            AppointmentSlot.scheduled_at == payload.scheduled_at,
            User.role == "priest",
            User.is_deleted.is_(False),
        )
        .with_for_update(of=AppointmentSlot)
    )
    by_key = select(Appointment).where(
        Appointment.parishioner_id == user.user_id, Appointment.idempotency_key == idempotency_key
    )
    first = db.scalar(by_key)
    if first is not None:
        same = (
            first.priest_id == payload.priest_id
            and first.scheduled_at == payload.scheduled_at
            and first.appointment_type == payload.appointment_type
            and first.notes == payload.notes
        )
        if not same:
            raise _conflict("IDEMPOTENCY_KEY_REUSED", "Этот ключ повтора уже использован для другой записи.")
        return AppointmentCreated(appointment_id=first.appointment_id)
    if slot is None:
        raise _not_found("Слот или священник не найден.")
    if slot.scheduled_at <= utcnow():
        raise field_error("scheduled_at", "Это время уже прошло.")
    if db.scalar(select(_slot_taken()).select_from(AppointmentSlot).where(AppointmentSlot.slot_id == slot.slot_id)):
        raise _conflict("SLOT_TAKEN", "Это время уже занято.")

    appointment = Appointment(
        parishioner_id=user.user_id,
        priest_id=slot.priest_id,
        scheduled_at=slot.scheduled_at,
        appointment_type=payload.appointment_type,
        notes=payload.notes,
        idempotency_key=idempotency_key,
    )
    db.add(appointment)
    try:
        db.flush()
    except IntegrityError:  # the same key was used for another slot at the same moment
        db.rollback()
        if db.scalar(by_key):
            raise _conflict("IDEMPOTENCY_KEY_REUSED", "Этот ключ повтора уже использован для другой записи.") from None
        raise _conflict("SLOT_TAKEN", "Это время уже занято.") from None
    _record_event(db, appointment.appointment_id, "requested")
    db.commit()
    log.info(
        "Appointment requested: id=%s priest=%s user=%s", appointment.appointment_id, slot.priest_id, user.user_id
    )
    return AppointmentCreated(appointment_id=appointment.appointment_id)


@router.get("/appointments", response_model=AppointmentPage, responses=errors(403))
def list_appointments(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("parishioner", "priest")),
):
    """A parishioner's own requests or the requests assigned to the priest, newest first."""
    mine = (Appointment.priest_id if user.role == "priest" else Appointment.parishioner_id) == user.user_id
    items = db.scalars(
        select(Appointment)
        .where(mine)
        .options(selectinload(Appointment.priest), selectinload(Appointment.parishioner))
        .order_by(Appointment.created_at.desc(), Appointment.appointment_id)
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(select(func.count()).select_from(Appointment).where(mine))
    return AppointmentPage(items=[_appointment_out(item) for item in items], total=total, limit=limit, offset=offset)


@router.patch("/appointments/{appointment_id}", response_model=AppointmentOut, responses=errors(403, 404, 409))
def change_appointment_status(
    appointment_id: uuid.UUID,
    change: AppointmentStatusIn,
    db: Session = Depends(get_db),
    priest: User = Depends(require_role("priest")),
):
    """Priest only. Approve or reject a request before the meeting starts, complete an approved one after it has
    ended. Somebody else's request is 404. Rejecting frees the slot."""
    item = db.scalar(
        select(Appointment)
        .where(Appointment.appointment_id == appointment_id, Appointment.priest_id == priest.user_id)
        .with_for_update()
    )
    if item is None:
        raise _not_found("Запись не найдена.")
    now, starts_at = utcnow(), item.scheduled_at
    if change.status == "completed":
        allowed = item.status == "approved" and now >= starts_at + SLOT_LENGTH
    else:
        allowed = item.status == "requested" and now < starts_at
    if not allowed:
        log.info("Appointment change rejected: id=%s %s -> %s", appointment_id, item.status, change.status)
        raise _conflict("INVALID_TRANSITION", "Статус записи нельзя изменить таким образом.")
    previous, item.status = item.status, change.status
    _record_event(db, appointment_id, change.status)
    db.commit()
    log.info(
        "Appointment changed: id=%s %s -> %s by priest=%s", appointment_id, previous, change.status, priest.user_id
    )
    return _appointment_out(item)
