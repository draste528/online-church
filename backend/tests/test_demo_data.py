"""Demo accounts and slots (backend/app/demo.py): a fresh database can show booking, the priest's cabinet
and analytics without any manual step, and production never gets the public demo password."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app import main
from backend.app.core.security import utcnow
from backend.app.db import get_db, init_db, make_engine
from backend.app.demo import DEMO_PASSWORD, MOSCOW, SLOT_DAYS, SLOT_TIMES, seed_demo
from backend.app.models import Appointment, AppointmentSlot, User

client = TestClient(main.app)


@pytest.fixture()
def engine():
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)

    def override_db():
        with Session(engine) as session:
            yield session

    main.app.dependency_overrides[get_db] = override_db
    yield engine
    main.app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def login(email: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": DEMO_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_fresh_database_gets_accounts_slots_and_one_request(engine):
    assert seed_demo(engine) == (3, SLOT_DAYS * len(SLOT_TIMES))

    with Session(engine) as session:
        roles = {email: role for email, role in session.execute(select(User.email, User.role))}
        assert roles == {"admin@example.com": "admin", "ioann@example.com": "priest", "anna@example.com": "parishioner"}
        assert session.scalar(select(func.count()).where(User.email_verified_at.is_(None))) == 0
        first = session.scalar(select(func.min(AppointmentSlot.scheduled_at)))
        assert first > utcnow() and first.astimezone(MOSCOW).hour == 10

    requests = client.get("/api/v1/appointments", headers=login("ioann@example.com")).json()["items"]
    assert [(r["parishioner"]["first_name"], r["status"]) for r in requests] == [("Анна", "requested")]
    assert client.get("/api/v1/auth/me", headers=login("admin@example.com")).json()["role"] == "admin"


def test_second_start_adds_nothing_and_old_slots_get_a_new_week(engine):
    seed_demo(engine)
    assert seed_demo(engine) == (0, 0)

    with Session(engine) as session:  # the demo database is a month old: every slot is in the past
        for slot in session.scalars(select(AppointmentSlot)):
            slot.scheduled_at -= timedelta(days=30)
        session.commit()
    assert seed_demo(engine) == (0, SLOT_DAYS * len(SLOT_TIMES))
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Appointment)) == 1  # Anna's request is not repeated


def test_a_real_user_with_a_demo_email_or_username_is_left_alone(engine):
    with Session(engine) as session:
        session.add(User(username="Ioann", email="real@example.com", password_hash="-", role="parishioner"))
        session.commit()

    assert seed_demo(engine) == (2, 0)  # no demo priest, so no slots and no request
    with Session(engine) as session:
        assert session.scalar(select(User.role).where(User.username == "Ioann")) == "parishioner"
        assert session.scalar(select(func.count()).select_from(Appointment)) == 0


@pytest.mark.parametrize(("environment", "seeded"), [("development", True), ("production", False)])
def test_startup_seeds_only_outside_production(monkeypatch, environment, seeded):
    calls = []
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("SEED_ON_STARTUP", "true")
    monkeypatch.setattr(main, "init_db", lambda: (True, "ok"))
    monkeypatch.setattr(main, "seed_demo", lambda engine: calls.append(engine) or (0, 0))
    monkeypatch.setattr(main, "get_engine", lambda: "engine")

    main.log_startup_report()

    assert calls == (["engine"] if seeded else [])
