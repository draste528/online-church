"""SEC-01: who may read the reports, and what the anonymous telemetry endpoint accepts."""
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from analytics.src import security
from analytics.src.api.main import app
from analytics.src.api.routes import sessions as sessions_route
from analytics.src.config import settings
from analytics.src.db import get_engine

BASE = "/api/v1/analytics"
SECRET = "test-only-analytics-secret-0123456789-0123456789"
SESSIONS = f"{BASE}/sessions"
PUBLIC = {("GET", "/health"), ("GET", f"{BASE}/donations/summary"), ("POST", SESSIONS)}
ADMIN_ONLY = [
    f"{BASE}/summary",
    f"{BASE}/funds-distribution",
    f"{BASE}/orders/summary",
    f"{BASE}/registrations/summary",
    f"{BASE}/sessions/summary",
]
SESSION = {"session_id": "sess_1", "started_at": "2026-12-18T10:00:00Z", "ended_at": "2026-12-18T10:05:00Z"}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET", SECRET)
    app.dependency_overrides.pop(security.require_admin)  # the real check, see conftest.py
    security._hits.clear()
    yield TestClient(app)
    security._hits.clear()


def token(secret=SECRET, algorithm="HS256", **overrides) -> dict:
    now = datetime.now(UTC)
    claims = {"sub": "0b9f3a52-5f0e-4c43-9a55-6a1f3f7f0c11", "role": "admin", "iat": now,
              "exp": now + timedelta(hours=1), "jti": "t", "iss": "online-church",
              "aud": "online-church-web", **overrides}
    claims = {name: value for name, value in claims.items() if value is not None}
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm=algorithm)}"}


def test_every_route_is_public_on_purpose_or_admin_only():
    served = {(method.upper(), path) for path, operations in app.openapi()["paths"].items() for method in operations}
    assert served == PUBLIC | {("GET", path) for path in ADMIN_ONLY}


@pytest.mark.parametrize("path", ADMIN_ONLY)
def test_reports_need_an_admin_token(client, path):
    anonymous = client.get(path)
    assert anonymous.status_code == 401 and anonymous.headers["www-authenticate"] == "Bearer"
    for role in ("parishioner", "priest", None):
        assert client.get(path, headers=token(role=role)).status_code == 403


def test_admin_token_opens_a_report(client):
    engine = create_engine("sqlite://")
    app.dependency_overrides[get_engine] = lambda: engine
    try:
        # 503 comes from the empty database, after the access check.
        assert client.get(f"{BASE}/orders/summary", headers=token()).status_code == 503
    finally:
        app.dependency_overrides.pop(get_engine)


def test_backend_tokens_are_accepted(client, monkeypatch):
    """The two services must agree on secret, algorithm, issuer, audience and the role claim."""
    from backend.app.core.security import create_access_token
    from backend.app.models import User

    monkeypatch.setenv("JWT_SECRET", SECRET)
    access, _ = create_access_token(User(user_id="0b9f3a52-5f0e-4c43-9a55-6a1f3f7f0c11", role="priest"))
    assert client.get(ADMIN_ONLY[0], headers={"Authorization": f"Bearer {access}"}).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        token(secret="attacker-secret-0123456789-0123456789-0123456789"),
        token(algorithm="HS384"),
        token(exp=datetime.now(UTC) - timedelta(minutes=1)),
        token(aud="another-service"),
        token(iss="another-issuer"),
        token(jti=None),
        {"Authorization": "Bearer " + jwt.encode({"role": "admin"}, None, algorithm="none")},
        {"Authorization": "Bearer not.a.jwt"},
    ],
    ids=["foreign-secret", "other-algorithm", "expired", "audience", "issuer", "no-jti", "alg-none", "garbage"],
)
def test_bad_tokens_are_401(client, headers):
    assert client.get(ADMIN_ONLY[0], headers=headers).status_code == 401


@pytest.mark.parametrize("secret", ["", "short"])
def test_reports_stay_closed_without_a_proper_secret(client, monkeypatch, secret):
    monkeypatch.setattr(settings, "JWT_SECRET", secret)
    assert client.get(ADMIN_ONLY[0], headers=token()).status_code == 503


@pytest.mark.parametrize(
    "bad",
    [
        {"duration_seconds": 31 * 24 * 3600},
        {"total_donated": 1_000_001},
        {"candles_lit_count": 10_001},
        {"pages_visited": ["/"] * 101},
        {"pages_visited": ["x" * 201]},
    ],
    ids=["duration", "amount", "count", "pages", "page-length"],
)
def test_session_values_out_of_bounds_are_422(client, bad):
    assert client.post(SESSIONS, json={**SESSION, **bad}).status_code == 422


def test_a_browser_beacon_is_stored(client, monkeypatch):
    """sessionTracker.ts: navigator.sendBeacon(url, JSON.stringify(payload)) arrives as text/plain."""
    stored = []

    class Engine:
        def begin(self):
            return nullcontext(SimpleNamespace(execute=lambda query, params: stored.append(params)))

    monkeypatch.setattr(sessions_route, "get_engine", Engine)
    payload = {**SESSION, "duration_seconds": 300, "pages_visited": ["/", "/shop"], "total_donated": 5,
               "total_ordered": 0, "chat_questions_count": 3, "candles_lit_count": 1, "language": "ru"}
    res = client.post(SESSIONS, content=json.dumps(payload), headers={"Content-Type": "text/plain;charset=UTF-8"})
    assert res.status_code == 201, res.text
    assert stored[0]["pages_visited"] == ["/", "/shop"] and stored[0]["chat_messages_count"] == 3


@pytest.mark.parametrize("body", ["", "not json", "[]", json.dumps({**SESSION, "total_donated": float("nan")})])
def test_a_malformed_session_is_422(client, body):
    assert client.post(SESSIONS, content=body).status_code == 422


def test_session_writes_are_rate_limited(client, monkeypatch):
    class Engine:
        def begin(self):
            raise RuntimeError("no database in this test")

    monkeypatch.setattr(sessions_route, "get_engine", Engine)
    monkeypatch.setattr(security.time, "time", lambda: 1_000_000_010.0)  # 50 s into a clock minute
    monkeypatch.setattr(settings, "SESSIONS_RATE_LIMIT_PER_MINUTE", 2)
    assert [client.post(SESSIONS, json=SESSION).status_code for _ in range(3)] == [500, 500, 429]
    assert client.post(SESSIONS, json=SESSION).headers["retry-after"] == "10"
    monkeypatch.setattr(security.time, "time", lambda: 1_000_000_020.0)  # the next minute
    assert client.post(SESSIONS, json=SESSION).status_code == 500
