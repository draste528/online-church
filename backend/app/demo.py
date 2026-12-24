"""Demo accounts and appointment slots for development, so a fresh database can show every feature.

Runs at startup when SEED_ON_STARTUP is on and ENVIRONMENT is not production (the password is public).
Accounts are created only if their email and username are free; the priest gets a new week of slots whenever
none of his slots lies in the future, so the demo keeps working on an old database.
"""
from datetime import datetime, timedelta

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from .api.appointments import MOSCOW, _record_event
from .core.security import hash_password, utcnow
from .models import Appointment, AppointmentSlot, User

DEMO_PASSWORD = "Demo-Church-2026"
ACCOUNTS = [  # admin, priest, parishioner: seed_demo relies on this order
    {"email": f"{username}@example.com", "username": username, "first_name": first, "last_name": last, "role": role}
    for username, first, last, role in [
        ("admin", "Админ", "Демо", "admin"),
        ("ioann", "Иоанн", "Петров", "priest"),
        ("anna", "Анна", "Иванова", "parishioner"),
    ]
]
SLOT_DAYS = 7
SLOT_TIMES = [(10, 0), (10, 30), (11, 0), (11, 30), (12, 0), (12, 30)]  # Moscow time, on the half-hour grid


def _get_or_create(session: Session, account: dict, password_hash: str) -> tuple[User | None, bool]:
    """The demo user and whether it was just created; None if a real user already took the email or username."""
    user = session.scalar(select(User).where(User.email == account["email"]))
    if user is not None:
        return (user if user.role == account["role"] else None), False
    if session.scalar(select(User.user_id).where(func.lower(User.username) == account["username"])):
        return None, False
    user = User(**account, password_hash=password_hash, email_verified_at=utcnow())
    session.add(user)
    session.flush()
    return user, True


def _open_week(session: Session, priest: User) -> list[AppointmentSlot]:
    """Slots from tomorrow on, unless the priest already has one in the future."""
    now = utcnow()
    if session.scalar(select(AppointmentSlot.slot_id).where(
        AppointmentSlot.priest_id == priest.user_id, AppointmentSlot.scheduled_at > now
    ).limit(1)):
        return []
    tomorrow = now.astimezone(MOSCOW).date() + timedelta(days=1)
    slots = [
        AppointmentSlot(
            priest_id=priest.user_id,
            scheduled_at=datetime(day.year, day.month, day.day, hour, minute, tzinfo=MOSCOW).astimezone(now.tzinfo),
        )
        for day in (tomorrow + timedelta(days=n) for n in range(SLOT_DAYS))
        for hour, minute in SLOT_TIMES
    ]
    session.add_all(slots)
    session.flush()
    return slots


def seed_demo(engine: Engine) -> tuple[int, int]:
    """Create the missing demo accounts and slots. Returns (accounts created, slots created)."""
    password_hash = hash_password(DEMO_PASSWORD)
    with Session(engine) as session:
        results = [_get_or_create(session, account, password_hash) for account in ACCOUNTS]
        (priest, _), (anna, anna_created) = results[1:]
        slots = _open_week(session, priest) if priest else []
        if priest and anna and anna_created and slots:  # one request waits for the priest's answer
            appointment = Appointment(
                parishioner_id=anna.user_id,
                priest_id=priest.user_id,
                scheduled_at=slots[0].scheduled_at,
                appointment_type="confession",
            )
            session.add(appointment)
            session.flush()
            _record_event(session, appointment.appointment_id, "requested")
        session.commit()
    return sum(created for _, created in results), len(slots)
