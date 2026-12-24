"""Access matrix: who may call which operation (OWASP review, task 7/5, A01 / API1 / API5).

docs/security/access-matrix.md lists the same table for people. Here every cell is a test:
- a role that is NOT allowed gets 401 (no token) or 403 (a signed-in user with the wrong role);
- a role that IS allowed gets anything but 401/403 (422 for an empty body and 404 for an unknown id are fine:
  the request got past the access check, which is all this module measures).

`test_every_route_is_in_the_matrix` fails when somebody adds an endpoint without a row here, so the matrix
cannot silently fall behind the API.
"""
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import User

AUTH = "/api/v1/auth"
PASSWORD = "Str0ngPass!"

ANON, PARISHIONER, PRIEST, ADMIN = "anonymous", "parishioner", "priest", "admin"
ROLES = [ANON, PARISHIONER, PRIEST, ADMIN]
EVERYONE = set(ROLES)
SIGNED_IN = {PARISHIONER, PRIEST, ADMIN}

# (method, path, body, roles allowed to call it). `{id}` is replaced by an id that exists (users) or a random one.
MATRIX = [
    ("GET", "/api/v1/priests", None, {PARISHIONER}),
    ("GET", "/api/v1/appointments", None, {PARISHIONER, PRIEST}),
    ("POST", "/api/v1/appointments", {}, {PARISHIONER}),
    ("PATCH", "/api/v1/appointments/{id}", {"status": "approved"}, {PRIEST}),
    ("GET", "/api/v1/appointments/slots", None, {PARISHIONER, PRIEST}),
    ("POST", "/api/v1/appointments/slots", {}, {PRIEST}),
    ("DELETE", "/api/v1/appointments/slots/{id}", None, {PRIEST}),
    ("GET", "/health", None, EVERYONE),
    ("GET", "/api/v1/items", None, EVERYONE),
    ("GET", "/api/v1/items/categories", None, EVERYONE),
    ("GET", "/api/v1/items/{id}", None, EVERYONE),
    ("GET", "/api/v1/search", None, EVERYONE),  # without q it answers 422: it got past the access check
    ("POST", "/api/v1/orders", {}, EVERYONE),
    ("GET", "/api/v1/orders/{id}", None, EVERYONE),
    ("PATCH", "/api/v1/orders/{id}/status", {"status": "assembling"}, {PRIEST, ADMIN}),
    ("POST", "/api/v1/donations", {}, EVERYONE),
    ("POST", "/api/v1/chats/messages", {}, EVERYONE),
    ("POST", f"{AUTH}/register", {}, EVERYONE),
    ("POST", f"{AUTH}/login", {}, EVERYONE),
    ("POST", f"{AUTH}/verify-email", {"token": "x"}, EVERYONE),
    ("POST", f"{AUTH}/resend-verification", None, SIGNED_IN),
    ("GET", f"{AUTH}/me", None, SIGNED_IN),
    ("PATCH", f"{AUTH}/me", {}, SIGNED_IN),
    ("POST", f"{AUTH}/change-password", {"current_password": "x", "new_password": "y"}, SIGNED_IN),
    ("PATCH", "/api/v1/users/{id}/role", {"role": "parishioner"}, {ADMIN}),
    ("GET", "/api/v1/analytics/appointments/summary", None, {ADMIN}),
]
# They are decided by the refresh_token cookie, not by a role: see the two tests at the end.
COOKIE_ROUTES = {("POST", f"{AUTH}/refresh"), ("POST", f"{AUTH}/logout")}


@pytest.fixture(autouse=True)
def database():
    """A fresh in-memory SQLite database for every test."""
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)

    def override_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    yield engine
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


@pytest.fixture()
def client():
    return TestClient(app, base_url="https://testserver")  # https: works for a Secure refresh cookie too


def register(client: TestClient) -> dict:
    tag = uuid.uuid4().hex[:10]
    payload = {"username": f"user_{tag}", "email": f"user{tag}@example.com", "password": PASSWORD}
    res = client.post(f"{AUTH}/register", json=payload)
    assert res.status_code == 201, res.text
    return {**payload, "user_id": res.json()["user_id"]}


def sign_in_as(client: TestClient, engine, role: str) -> dict:
    """Register a user, give them `role` and return the Authorization header of their login."""
    user = register(client)
    with Session(engine) as session:
        session.get(User, uuid.UUID(user["user_id"])).role = role
        session.commit()
    res = client.post(f"{AUTH}/login", json={"email": user["email"], "password": PASSWORD})
    assert res.status_code == 200, res.text
    client.cookies.clear()  # every request below carries only what the test sends on purpose
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def normalise(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{id}", path)


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    ("method", "template", "body", "allowed"), MATRIX, ids=[f"{m} {p}" for m, p, _, _ in MATRIX]
)
def test_access_matrix(client, database, method, template, body, allowed, role):
    target = register(client)  # somebody else: the object of the role change and the item id slot
    headers = {} if role == ANON else sign_in_as(client, database, role)
    object_id = target["user_id"] if "/users/" in template else str(uuid.uuid4())
    res = client.request(method, template.replace("{id}", object_id), json=body, headers=headers)
    if role in allowed:
        assert res.status_code not in (401, 403), f"{role} must be let in to {method} {template}: {res.text}"
    else:
        expected = 401 if role == ANON else 403
        assert res.status_code == expected, f"{role} on {method} {template}: {res.status_code} {res.text}"


def test_every_route_is_in_the_matrix():
    """A new endpoint needs a row in MATRIX (and in docs/security/access-matrix.md) before it can be merged."""
    documented = {(method, normalise(path)) for method, path, _, _ in MATRIX} | COOKIE_ROUTES
    # The OpenAPI schema lists every served operation, however the routers are nested (it is what Swagger shows).
    actual = {
        (method.upper(), normalise(path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    }
    missing, stale = sorted(actual - documented), sorted(documented - actual)
    assert actual == documented, f"not in the matrix: {missing}; in the matrix but not in the API: {stale}"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("DELETE", "/api/v1/items/{id}"),  # nobody can delete or replace catalogue items through the API
        ("PUT", "/api/v1/items/{id}"),
        ("POST", "/api/v1/items"),
        ("PUT", "/api/v1/orders"),
        ("DELETE", "/api/v1/orders"),
        ("GET", "/api/v1/donations"),  # the list of donations is not public
        ("DELETE", "/api/v1/users/{id}/role"),
        ("PUT", "/api/v1/users/{id}/role"),
        ("DELETE", f"{AUTH}/me"),
    ],
)
def test_other_http_methods_are_not_served(client, method, path):
    """BFLA: changing the method on a known address (GET -> DELETE, PUT) must not reach a handler."""
    res = client.request(method, path.replace("{id}", str(uuid.uuid4())))
    assert res.status_code == 405, f"{method} {path}: {res.status_code} {res.text}"


def test_refresh_without_a_cookie_is_refused(client):
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_logout_without_a_cookie_is_harmless(client):
    assert client.post(f"{AUTH}/logout").status_code == 204
