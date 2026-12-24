"""Booking a priest (BE-055, SCRUM-24): the contract the frontend of SCRUM-38 relies on.

The API tests run on SQLite. Locks, the migration and the event journal need PostgreSQL 16: those tests run when
APPOINTMENTS_TEST_DATABASE_URL is set (CI sets it) and work in a temporary database.

TODO(Anton): limits of limit/offset, notes length, deleted and demoted priests, slots around midnight in Moscow.
"""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.api import appointments as module
from backend.app.core.security import create_access_token, hash_password
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import User

API = "/api/v1/appointments"
SLOTS = f"{API}/slots"
ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)  # 12:00 in Moscow
SLOT = "2026-12-21T10:00:00+03:00"
SLOT_UTC = "2026-12-21T07:00:00Z"
START = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)

client = TestClient(app)


def use(engine):
    def override_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = override_db


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The clock of the booking rules; tokens keep using the real one."""
    current = {"now": NOW}
    monkeypatch.setattr(module, "utcnow", lambda: current["now"])
    yield current
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def database():
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)
    use(engine)
    yield engine
    engine.dispose()


class Person:
    def __init__(self, engine, role: str, first_name: str = "Иоанн", verified: bool = True):
        tag = uuid.uuid4().hex
        with Session(engine, expire_on_commit=False) as session:
            user = User(username=tag, email=f"{tag}@example.com", password_hash="-", role=role, first_name=first_name,
                        email_verified_at=NOW if verified else None)
            session.add(user)
            session.commit()
        self.id = str(user.user_id)
        self.headers = {"Authorization": f"Bearer {create_access_token(user)[0]}"}

    def call(self, method: str, path: str, **kwargs):
        return client.request(method, path, headers={**self.headers, **kwargs.pop("headers", {})}, **kwargs)

    def open_slot(self, at: str = SLOT):
        return self.call("POST", SLOTS, json={"scheduled_at": at})

    def slots(self, priest, day: str = "2026-12-21"):
        res = self.call("GET", SLOTS, params={"priest_id": priest.id, "date": day})
        assert res.status_code == 200, res.text
        return res.json()

    def book(self, priest, at: str = SLOT, key: str | None = None, kind: str = "pastoral_talk"):
        body = {"priest_id": priest.id, "scheduled_at": at, "appointment_type": kind}
        return self.call("POST", API, json=body, headers={"Idempotency-Key": key or str(uuid.uuid4())})

    def set_status(self, appointment_id: str, status: str):
        return self.call("PATCH", f"{API}/{appointment_id}", json={"status": status})


@pytest.fixture()
def priest(database):
    return Person(database, "priest")


@pytest.fixture()
def olga(database):
    return Person(database, "parishioner", "Ольга")


def code(res) -> str:
    assert res.status_code == 409, res.text
    return res.json()["detail"]["code"]


def test_the_seven_operations_are_in_openapi():
    operations = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if path.startswith((API, "/api/v1/priests"))
    }
    assert operations == {
        ("GET", "/api/v1/priests"),
        ("GET", SLOTS),
        ("POST", SLOTS),
        ("DELETE", f"{SLOTS}/{{slot_id}}"),
        ("GET", API),
        ("POST", API),
        ("PATCH", f"{API}/{{appointment_id}}"),
    }


def test_booking_from_slot_to_completed(priest, olga, clock):
    opened = priest.open_slot()
    assert opened.status_code == 201
    slot = opened.json()
    assert slot == {"slot_id": slot["slot_id"], "scheduled_at": SLOT_UTC, "is_free": True}
    assert olga.call("GET", "/api/v1/priests").json() == [
        {"user_id": priest.id, "first_name": "Иоанн", "last_name": None}
    ]
    assert olga.slots(priest) == [slot]

    created = olga.book(priest, slot["scheduled_at"])
    assert created.status_code == 201
    appointment_id = created.json()["appointment_id"]
    assert created.json() == {"appointment_id": appointment_id, "status": "requested"}
    assert olga.slots(priest) == []  # visitors see only what can be booked
    assert priest.slots(priest) == [{**slot, "is_free": False}]

    approved = priest.set_status(appointment_id, "approved")
    assert approved.status_code == 200
    clock["now"] = START + timedelta(minutes=29)
    assert code(priest.set_status(appointment_id, "completed")) == "INVALID_TRANSITION"
    clock["now"] = START + timedelta(minutes=30)
    assert priest.set_status(appointment_id, "completed").json()["status"] == "completed"

    page = olga.call("GET", API, params={"limit": 100, "offset": 0}).json()
    assert page["total"] == 1 and page["limit"] == 100 and page["offset"] == 0
    item = page["items"][0]
    assert item.pop("created_at").endswith("Z")
    assert item == {
        "appointment_id": appointment_id,
        "scheduled_at": SLOT_UTC,
        "appointment_type": "pastoral_talk",
        "status": "completed",
        "notes": None,
        "priest": {"user_id": priest.id, "first_name": "Иоанн", "last_name": None},
        "parishioner": {"user_id": olga.id, "first_name": "Ольга", "last_name": None},
    }


def test_retry_returns_the_first_result_and_books_once(priest, olga):
    priest.open_slot()
    priest.open_slot("2026-12-21T10:30:00+03:00")
    key = str(uuid.uuid4())
    first = olga.book(priest, key=key)
    priest.set_status(first.json()["appointment_id"], "approved")

    again = olga.book(priest, SLOT_UTC, key=key)  # the same moment written in UTC

    assert (again.status_code, again.json()) == (201, first.json())
    assert olga.call("GET", API).json()["total"] == 1
    assert code(olga.book(priest, key=key, kind="confession")) == "IDEMPOTENCY_KEY_REUSED"
    assert code(olga.book(priest, "2026-12-21T10:30:00+03:00", key=key)) == "IDEMPOTENCY_KEY_REUSED"


def test_the_same_key_of_another_user_is_independent(database, priest, olga):
    priest.open_slot()
    key = str(uuid.uuid4())
    assert olga.book(priest, key=key).status_code == 201
    assert code(Person(database, "parishioner").book(priest, key=key)) == "SLOT_TAKEN"


def test_rejection_frees_the_slot(database, priest, olga):
    slot_id = priest.open_slot().json()["slot_id"]
    first = olga.book(priest).json()["appointment_id"]
    assert code(priest.call("DELETE", f"{SLOTS}/{slot_id}")) == "SLOT_NOT_CLOSABLE"

    assert priest.set_status(first, "rejected").status_code == 200
    assert code(priest.set_status(first, "approved")) == "INVALID_TRANSITION"
    second = Person(database, "parishioner").book(priest)
    assert second.status_code == 201
    priest.set_status(second.json()["appointment_id"], "rejected")
    assert priest.call("DELETE", f"{SLOTS}/{slot_id}").status_code == 204
    assert olga.book(priest).status_code == 404


def test_no_decision_after_the_start(priest, olga, clock):
    priest.open_slot()
    appointment_id = olga.book(priest).json()["appointment_id"]
    clock["now"] = START
    assert code(priest.set_status(appointment_id, "approved")) == "INVALID_TRANSITION"
    assert olga.slots(priest) == []
    assert olga.book(priest).status_code == 422  # the time has passed


def test_slot_rules(priest):
    for bad in (
        "2026-12-18T12:00:00+03:00",  # now
        "2026-12-21T10:15:00+03:00",  # not on the half-hour grid
        "2026-12-21T10:00:00",  # no offset
        "2027-02-17T00:00:00+03:00",  # day 61
        "0001-01-01T00:00:00+03:00",
        "9999-12-31T23:30:00-03:00",
    ):
        assert priest.open_slot(bad).status_code == 422, bad
    assert priest.open_slot("2027-02-16T23:30:00+03:00").status_code == 201  # day 60
    assert priest.open_slot().status_code == 201
    assert code(priest.open_slot(SLOT_UTC)) == "SLOT_ALREADY_EXISTS"


def test_a_day_is_a_moscow_day(priest):
    priest.open_slot("2026-12-21T00:00:00+03:00")  # still the 20th in UTC
    assert len(priest.slots(priest, "2026-12-21")) == 1
    assert priest.slots(priest, "2026-12-20") == []


def test_booking_needs_a_valid_key(priest, olga):
    priest.open_slot()
    body = {"priest_id": priest.id, "scheduled_at": SLOT, "appointment_type": "confession"}
    assert olga.call("POST", API, json=body).status_code == 422
    assert olga.book(priest, key="not-a-uuid").status_code == 422


def test_booking_needs_a_verified_email(database, priest):
    priest.open_slot()
    newcomer = Person(database, "parishioner", verified=False)
    res = newcomer.book(priest)
    assert res.status_code == 403 and res.json()["detail"]["code"] == "EMAIL_NOT_VERIFIED"
    assert newcomer.call("GET", API).status_code == 200


def test_access_by_role(database, priest, olga):
    admin = Person(database, "admin")
    any_id = uuid.uuid4()
    booking = {"priest_id": priest.id, "scheduled_at": SLOT, "appointment_type": "confession"}
    slots = {"priest_id": priest.id, "date": "2026-12-21"}
    matrix = [  # the same as docs/security/access-matrix.md: admins have no part in booking
        ("GET", "/api/v1/priests", {}, {"parishioner"}),
        ("GET", SLOTS, {"params": slots}, {"parishioner", "priest"}),
        ("POST", SLOTS, {"json": {"scheduled_at": SLOT}}, {"priest"}),
        ("DELETE", f"{SLOTS}/{any_id}", {}, {"priest"}),
        ("GET", API, {}, {"parishioner", "priest"}),
        ("POST", API, {"json": booking, "headers": {"Idempotency-Key": str(any_id)}}, {"parishioner"}),
        ("PATCH", f"{API}/{any_id}", {"json": {"status": "approved"}}, {"priest"}),
    ]
    for method, path, kwargs, allowed in matrix:
        assert client.request(method, path, **kwargs).status_code == 401
        for role, person in {"parishioner": olga, "priest": priest, "admin": admin}.items():
            refused = person.call(method, path, **kwargs).status_code == 403
            assert refused is (role not in allowed), f"{role} {method} {path}"


def test_other_peoples_objects_are_hidden(database, priest, olga):
    slot_id = priest.open_slot().json()["slot_id"]
    appointment_id = olga.book(priest).json()["appointment_id"]
    other_priest, stranger = Person(database, "priest"), Person(database, "parishioner")

    assert other_priest.call("DELETE", f"{SLOTS}/{slot_id}").status_code == 404
    assert other_priest.set_status(appointment_id, "approved").status_code == 404
    for person in (other_priest, stranger):
        assert person.call("GET", API).json()["items"] == []


# --- PostgreSQL 16 -------------------------------------------------------------------------------------


def run_sql(engine, name: str) -> None:
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cursor:
            cursor.execute((ROOT / name).read_text(encoding="utf-8"))
        raw.commit()
    finally:
        raw.close()


@pytest.fixture()
def postgres():
    url = os.environ.get("APPOINTMENTS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires APPOINTMENTS_TEST_DATABASE_URL pointing to a PostgreSQL test server")
    name = f"booking_test_{uuid.uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    engine = make_engine(make_url(url).set(database=name).render_as_string(hide_password=False))
    try:
        run_sql(engine, "docs/church_db_init.sql")
        run_sql(engine, "analytics/sql/06_appointment_metrics.sql")
        use(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.exec_driver_sql(f"DROP DATABASE {name}")
        admin.dispose()


def booking_schema(engine) -> list[tuple]:
    with engine.connect() as conn:
        columns = conn.execute(text(
            "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
            "WHERE table_name IN ('appointments', 'appointment_slots') ORDER BY 1, 2"
        )).all()
        indexes = conn.execute(text(
            "SELECT tablename, indexname, indexdef FROM pg_indexes "
            "WHERE tablename IN ('appointments', 'appointment_slots') ORDER BY 1, 2"
        )).all()
    return [tuple(row) for row in (*columns, *indexes)]


def test_migration_brings_an_old_database_to_the_new_schema(postgres):
    fresh = booking_schema(postgres)
    priest, olga = Person(postgres, "priest"), Person(postgres, "parishioner")
    with postgres.begin() as conn:  # back to the schema before BE-055, with a row in it
        conn.execute(text("DROP TABLE appointment_slots"))
        conn.execute(text("DROP INDEX uq_appointments_active_slot, uq_appointments_idempotency"))
        conn.execute(text("ALTER TABLE appointments DROP COLUMN idempotency_key"))
        conn.execute(
            text("INSERT INTO appointments (parishioner_id, priest_id, scheduled_at, appointment_type) "
                 "VALUES (:parishioner, :priest, :at, 'confession')"),
            {"parishioner": olga.id, "priest": priest.id, "at": START},
        )

    run_sql(postgres, "analytics/sql/08_appointment_slots.sql")
    run_sql(postgres, "analytics/sql/08_appointment_slots.sql")

    assert booking_schema(postgres) == fresh
    assert olga.call("GET", API).json()["total"] == 1


def test_migration_converts_the_booking_draft_schema(postgres):
    """A database that ran the draft 07_booking.sql: closed slots go, keys move into appointments."""
    fresh = booking_schema(postgres)
    priest, olga = Person(postgres, "priest"), Person(postgres, "parishioner")
    key = uuid.uuid4()
    with postgres.begin() as conn:
        conn.execute(text("DROP TABLE appointment_slots"))
        conn.execute(text("DROP INDEX uq_appointments_active_slot, uq_appointments_idempotency"))
        conn.execute(text("ALTER TABLE appointments DROP COLUMN idempotency_key"))
        conn.execute(text(
            "CREATE TABLE appointment_slots (slot_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
            "priest_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE, "
            "scheduled_at timestamptz NOT NULL, closed boolean NOT NULL DEFAULT false)"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX uq_open_slot ON appointment_slots(priest_id, scheduled_at) WHERE closed IS FALSE"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX uq_active_booking ON appointments(priest_id, scheduled_at) "
            "WHERE status IN ('requested','approved')"
        ))
        for at, closed in ((START, False), (START, True), (START + timedelta(minutes=30), True)):
            conn.execute(text("INSERT INTO appointment_slots (priest_id, scheduled_at, closed) VALUES (:p, :at, :c)"),
                         {"p": priest.id, "at": at, "c": closed})
        appointment_id = conn.execute(
            text("INSERT INTO appointments (parishioner_id, priest_id, scheduled_at, appointment_type) "
                 "VALUES (:parishioner, :priest, :at, 'confession') RETURNING appointment_id"),
            {"parishioner": olga.id, "priest": priest.id, "at": START},
        ).scalar_one()
        conn.execute(text(
            "CREATE TABLE appointment_keys (parishioner_id uuid REFERENCES users(user_id) ON DELETE CASCADE, "
            "key uuid NOT NULL, appointment_id uuid NOT NULL REFERENCES appointments(appointment_id) "
            "ON DELETE CASCADE, expires_at timestamptz NOT NULL, PRIMARY KEY (parishioner_id, key))"
        ))
        conn.execute(text("INSERT INTO appointment_keys VALUES (:p, :k, :a, now() + interval '1 day')"),
                     {"p": olga.id, "k": key, "a": appointment_id})

    run_sql(postgres, "analytics/sql/08_appointment_slots.sql")
    run_sql(postgres, "analytics/sql/08_appointment_slots.sql")

    assert booking_schema(postgres) == fresh
    with postgres.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM appointment_slots")).scalar_one() == 1
        assert conn.execute(text("SELECT idempotency_key FROM appointments")).scalar_one() == key
        assert conn.execute(text("SELECT to_regclass('appointment_keys')")).scalar_one() is None


def test_account_migrations_keep_old_users_signed_up_and_verified(postgres):
    """07 and 09 on the schema before BE-006: an old account logs in and may book."""
    email, password = "old@example.com", "Str0ngPass!"
    with Session(postgres) as session:
        session.add(User(username="old", email=email, password_hash=hash_password(password), role="parishioner"))
        session.commit()
    with postgres.begin() as conn:
        for column in ("failed_login_attempts", "locked_until", "last_login_at", "email_verified_at"):
            conn.execute(text(f"ALTER TABLE users DROP COLUMN {column}"))
        conn.execute(text("ALTER TABLE shop_orders DROP COLUMN IF EXISTS user_id"))
        conn.execute(text("DROP TABLE refresh_tokens"))
        conn.execute(text(
            "CREATE TABLE refresh_tokens (token_hash VARCHAR(64) PRIMARY KEY, "
            "user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE, "
            "expires_at TIMESTAMP WITH TIME ZONE NOT NULL, created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW())"
        ))

    for name in ("07_auth_accounts", "09_email_verification") * 2:
        run_sql(postgres, f"analytics/sql/{name}.sql")

    with TestClient(app, base_url="https://testserver") as browser:
        token = browser.post("/api/v1/auth/login", json={"email": email, "password": password}).json()["access_token"]
        profile = browser.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
        assert profile["email_verified"] is True
        assert browser.post("/api/v1/auth/refresh").status_code == 200


def test_parallel_bookings_on_postgres(postgres):
    priest = Person(postgres, "priest")
    people = [Person(postgres, "parishioner") for _ in range(6)]
    priest.open_slot()
    with ThreadPoolExecutor(len(people)) as pool:
        results = list(pool.map(lambda person: person.book(priest), people))
    assert sorted(res.status_code for res in results) == [201] + [409] * 5
    assert {code(res) for res in results if res.status_code == 409} == {"SLOT_TAKEN"}

    priest.open_slot("2026-12-21T11:00:00+03:00")
    key = str(uuid.uuid4())
    with ThreadPoolExecutor(6) as pool:  # a nervous client repeats one request
        repeats = list(pool.map(lambda _: people[0].book(priest, "2026-12-21T11:00:00+03:00", key=key), range(6)))
    assert {res.status_code for res in repeats} == {201}
    assert len({res.json()["appointment_id"] for res in repeats}) == 1


def test_events_are_recorded_with_the_change_on_postgres(postgres, clock):
    priest, olga = Person(postgres, "priest"), Person(postgres, "parishioner")
    priest.open_slot()
    key = str(uuid.uuid4())
    appointment_id = olga.book(priest, key=key).json()["appointment_id"]
    olga.book(priest, key=key)
    priest.set_status(appointment_id, "approved")
    assert priest.set_status(appointment_id, "rejected").status_code == 409
    clock["now"] = START + timedelta(hours=1)
    assert priest.set_status(appointment_id, "completed").status_code == 200

    with postgres.connect() as conn:
        rows = conn.execute(text("SELECT appointment_id::text, event_type FROM appointment_events.events")).all()
    assert sorted(tuple(row) for row in rows) == [(appointment_id, e) for e in ("approved", "completed", "requested")]
