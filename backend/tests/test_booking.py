from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import User


@pytest.fixture()
def actors():
    engine = make_engine("sqlite://")
    assert init_db(engine, seed=False)[0]

    def database():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = database
    try:
        result = []
        with Session(engine) as db:
            for i, role in enumerate(("priest", "parishioner", "priest", "parishioner", "admin")):
                user = User(username=str(i), email=f"{i}@example.org", password_hash="unused", role=role,
                            email_verified_at=datetime.now(UTC))  # booking needs a verified email
                db.add(user)
                db.flush()
                result.append((str(user.user_id), {"Authorization": "Bearer " + create_access_token(user)[0]}))
            db.commit()
        yield result
    finally:
        app.dependency_overrides.pop(get_db)
        engine.dispose()


def test_booking(actors):
    client = TestClient(app)
    (uid, p), (_, m), (_, other), (_, second), (_, admin) = actors
    base = "/api/v1/appointments"
    slots = base + "/slots"
    start = (datetime.now(UTC) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    opening = {"scheduled_at": start.isoformat()}
    assert client.get(base).status_code == 401
    assert client.get(base, headers=admin).status_code == 403
    assert client.post(slots, headers=m, json=opening).status_code == 403
    assert (
        client.post(slots, headers=p, json={"scheduled_at": start.replace(tzinfo=None).isoformat()}).status_code == 422
    )
    assert client.post(slots, headers=p, json={**opening, "notes": "private"}).status_code == 422
    assert len(client.get("/api/v1/priests", headers=m).json()) == 2
    slot = client.post(slots, headers=p, json=opening)
    assert slot.status_code == 201
    assert client.post(slots, headers=p, json=opening).status_code == 409
    url = slots + "/" + slot.json()["slot_id"]
    assert client.delete(url, headers=other).status_code == 404
    query = {"priest_id": uid, "date": start.date().isoformat()}
    assert client.get(slots, params=query, headers=m).json() == [slot.json()]
    body = {**opening, "priest_id": uid, "appointment_type": "confession"}
    headers = {**m, "Idempotency-Key": str(uuid4())}
    res = client.post(base, headers=headers, json=body)
    assert res.status_code == 201
    assert res.headers["cache-control"] == "no-store"
    target = base + "/" + res.json()["appointment_id"]
    assert client.delete(url, headers=p).status_code == 409
    assert not client.get(slots, params=query, headers=m).json()
    assert client.get(base, headers=second).json()["total"] == 0
    assert client.post(base, headers={**second, "Idempotency-Key": str(uuid4())}, json=body).status_code == 409
    assert client.post(base, headers=headers, json={**body, "appointment_type": "pastoral_talk"}).status_code == 409
    assert client.patch(target, headers=other, json={"status": "approved"}).status_code == 404
    assert client.patch(target, headers=p, json={"status": "completed"}).status_code == 409
    assert client.patch(target, headers=p, json={"status": "rejected"}).status_code == 200
    assert client.post(base, headers=headers, json=body).json() == res.json()
    assert client.get(base, headers=m).json()["items"][0]["status"] == "rejected"
    assert client.delete(url, headers=p).status_code == 204
    assert client.delete(url, headers=p).status_code == 404  # closing deletes the slot; a gone slot is not found
