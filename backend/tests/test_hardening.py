"""OWASP review fixes (docs/security/owasp-review.md): SEC-05 write limits, SEC-08 refusals in the log,
SEC-09 no API docs in production, SEC-13 a demo reply without setting names."""
import logging
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.api.chat import DEMO_REPLY
from backend.app.core.security import create_access_token
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import User

client = TestClient(app)


@pytest.fixture()
def parishioner():
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)

    def override_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with Session(engine, expire_on_commit=False) as session:
        user = User(username="olga", email="olga@example.com", password_hash="-", role="parishioner")
        session.add(user)
        session.commit()
    yield {"Authorization": f"Bearer {create_access_token(user)[0]}"}
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def test_write_endpoints_are_limited_per_ip_and_endpoint(monkeypatch):
    monkeypatch.setenv("WRITE_RATE_LIMIT_PER_MINUTE", "2")
    for key in ("OPENROUTER_API_KEY", "HIVE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    message = {"content": "Как подготовиться к исповеди?"}

    assert [client.post("/api/v1/chats/messages", json=message).status_code for _ in range(2)] == [200, 200]
    limited = client.post("/api/v1/chats/messages", json=message)
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    assert client.post("/api/v1/donations", json={}).status_code == 422  # another endpoint, its own count


def test_refusals_are_logged_without_the_token(parishioner, caplog):
    caplog.set_level(logging.WARNING, logger="backend.app.core.security")
    forged = "not-a-real-token"

    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert client.patch("/api/v1/users/00000000-0000-0000-0000-000000000000/role",
                        json={"role": "admin"}, headers=parishioner).status_code == 403

    text = caplog.text
    assert "access token rejected: invalid" in text
    assert "access denied:" in text and "role=parishioner PATCH /api/v1/users/" in text
    assert forged not in text and parishioner["Authorization"].split()[1] not in text


@pytest.mark.parametrize("module", ["backend.app.main", "analytics.src.api.main"])
def test_production_serves_no_api_docs(module):
    env = {**os.environ, "ENVIRONMENT": "production", "JWT_SECRET": "x" * 48, "PYTHONPATH": "."}
    code = f"from {module} import app; print(app.docs_url, app.redoc_url, app.openapi_url)"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["None", "None", "None"]


def test_demo_reply_names_no_settings():
    assert "KEY" not in DEMO_REPLY and "_" not in DEMO_REPLY
