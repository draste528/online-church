"""Attempts to get around authentication and authorization (SCRUM-32 / TE-003).

`test_auth.py` checks that the auth feature works as designed. This module takes the attacker's side: every test
sends a request that should NOT get through (no token, a forged token, a token sent the wrong way, a revoked
session, a role the caller does not have, mass assignment, brute force) and checks that it is refused, that the
state did not change and that nothing sensitive leaks.

Contract under test (backend/app/api/auth.py, users.py, core/security.py):
- protected routes need `Authorization: Bearer <JWT>`; every failure is 401, a wrong role is 403;
- the access token is HS256 with iss and aud; its role claim is informational, the server reads the role from the
  database on every request;
- the refresh token is an opaque HttpOnly cookie (Path=/api/v1/auth, SameSite=Strict, Secure with COOKIE_SECURE),
  replaced on every /refresh;
- logout and change-password revoke refresh sessions; the fifth failed login in a row locks the account with 423.
"""
import base64
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import jwt_secret
from backend.app.core.security import TOKEN_AUDIENCE, TOKEN_ISSUER
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import User

AUTH = "/api/v1/auth"
ROLE = "/api/v1/users/{}/role"
PASSWORD = "Str0ngPass!"
NEW_PASSWORD = "An0therPass!2026"
WRONG_PASSWORD = "Wr0ngPassword!1"
ATTACKER_KEY = "attacker-secret-key-0123456789-0123456789"
EVIL_ORIGIN = "https://evil.example"


@pytest.fixture(autouse=True)
def database(monkeypatch):
    """A fresh in-memory SQLite database and production-like cookies for every test."""
    monkeypatch.setenv("COOKIE_SECURE", "true")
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
    # https, because the refresh cookie is Secure here. No `with`: the lifespan is not needed here.
    return TestClient(app, base_url="https://testserver")


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unsigned_jwt(claims: dict) -> str:
    """A token that claims alg=none and has an empty signature."""
    return f"{b64(json.dumps({'alg': 'none', 'typ': 'JWT'}).encode())}.{b64(json.dumps(claims).encode())}."


def claims_for(user_id: str, **overrides) -> dict:
    """Every claim the server requires, so that a refusal is caused by the one thing a test breaks."""
    now = datetime.now(timezone.utc)
    return {
        "sub": user_id,
        "iat": now,
        "exp": now + timedelta(hours=1),
        "jti": uuid.uuid4().hex,
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        **overrides,
    }


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def register(client: TestClient, **overrides) -> dict:
    """Register a parishioner with unique credentials; returns the credentials plus the user_id."""
    tag = uuid.uuid4().hex[:10]
    payload = {"username": f"user_{tag}", "email": f"user{tag}@example.com", "password": PASSWORD, **overrides}
    res = client.post(f"{AUTH}/register", json=payload)
    assert res.status_code == 201, res.text
    return {**payload, "user_id": res.json()["user_id"]}


def log_in(client: TestClient, user: dict, password: str | None = None):
    return client.post(f"{AUTH}/login", json={"email": user["email"], "password": password or user["password"]})


def refresh_cookie(res) -> str | None:
    for header in res.headers.get_list("set-cookie"):
        if header.startswith("refresh_token="):
            return header.split(";", 1)[0].split("=", 1)[1]
    return None


def session_for(client: TestClient) -> tuple[dict, str, str]:
    """Register and log in. Returns (user, access token, refresh cookie value).

    The cookie jar is emptied afterwards: every test sends its credentials explicitly, never by accident.
    """
    user = register(client)
    res = log_in(client, user)
    assert res.status_code == 200, res.text
    refresh = refresh_cookie(res)
    assert refresh, "login must set the refresh_token cookie"
    client.cookies.clear()
    return user, res.json()["access_token"], refresh


def cookie(refresh: str) -> dict:
    return {"Cookie": f"refresh_token={refresh}"}


def set_role(engine, user_id: str, role: str) -> None:
    with Session(engine) as session:
        session.get(User, uuid.UUID(user_id)).role = role
        session.commit()


def role_of(engine, user_id: str) -> str:
    with Session(engine) as session:
        return session.scalars(select(User.role).where(User.user_id == uuid.UUID(user_id))).one()


# 1. Protected routes refuse missing or malformed credentials
PROTECTED = [
    ("GET", f"{AUTH}/me", None),
    ("PATCH", f"{AUTH}/me", {"first_name": "Ольга"}),
    ("POST", f"{AUTH}/change-password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
]
BAD_HEADERS = {
    "no-header": {},
    "empty-bearer": {"Authorization": "Bearer "},
    "basic-scheme": {"Authorization": "Basic dXNlcjpwYXNz"},
    "garbage-token": {"Authorization": "Bearer not.a.jwt"},
    "literal-null": {"Authorization": "Bearer null"},
    "literal-undefined": {"Authorization": "Bearer undefined"},
    "token-without-scheme": {"Authorization": "abc.def.ghi"},
}


@pytest.mark.parametrize("header", BAD_HEADERS.values(), ids=BAD_HEADERS.keys())
@pytest.mark.parametrize(("method", "path", "body"), PROTECTED, ids=["get-me", "patch-me", "change-password"])
def test_protected_route_rejects_missing_or_malformed_credentials(client, method, path, body, header):
    res = client.request(method, path, json=body, headers=header)

    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


# 2. Forged and tampered access tokens
def test_claims_for_builds_an_acceptable_token(client):
    """Control: without this the refusals below could pass because of an unrelated missing claim."""
    user, _, _ = session_for(client)
    token = jwt.encode(claims_for(user["user_id"]), jwt_secret(), algorithm="HS256")

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 200


def test_token_signed_with_a_foreign_secret_is_rejected(client):
    user, _, _ = session_for(client)
    token = jwt.encode(claims_for(user["user_id"]), ATTACKER_KEY, algorithm="HS256")

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401


def test_unsigned_token_with_alg_none_is_rejected(client):
    user, _, _ = session_for(client)

    token = unsigned_jwt(claims_for(user["user_id"], iat=1, exp=4102444800))

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401


def test_token_signed_with_another_algorithm_is_rejected(client):
    user, _, _ = session_for(client)
    token = jwt.encode(claims_for(user["user_id"]), jwt_secret(), algorithm="HS512")

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401


def test_expired_token_is_rejected_even_with_a_valid_signature(client):
    user, _, _ = session_for(client)
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    token = jwt.encode(claims_for(user["user_id"], iat=past, exp=past + timedelta(hours=1)), jwt_secret(), "HS256")

    res = client.get(f"{AUTH}/me", headers=bearer(token))

    assert res.status_code == 401


@pytest.mark.parametrize("missing", ["exp", "iat", "sub", "jti", "iss", "aud"])
def test_signed_token_without_a_required_claim_is_rejected(client, missing):
    user, _, _ = session_for(client)
    claims = claims_for(user["user_id"])
    del claims[missing]

    token = jwt.encode(claims, jwt_secret(), algorithm="HS256")

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401


@pytest.mark.parametrize("sub", ["admin", "1", "", str(uuid.uuid4())], ids=["name", "number", "empty", "unknown-uuid"])
def test_signed_token_for_a_nonexistent_user_is_rejected(client, sub):
    token = jwt.encode(claims_for(sub), jwt_secret(), algorithm="HS256")

    assert client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401


def test_real_token_with_swapped_payload_is_rejected(client):
    _, access, _ = session_for(client)
    head, _, signature = access.split(".")
    payload = b64(json.dumps(claims_for(str(uuid.uuid4()), iat=1, exp=4102444800)).encode())

    assert client.get(f"{AUTH}/me", headers=bearer(f"{head}.{payload}.{signature}")).status_code == 401


def test_real_token_with_stripped_signature_is_rejected(client):
    _, access, _ = session_for(client)
    head, payload, _ = access.split(".")

    assert client.get(f"{AUTH}/me", headers=bearer(f"{head}.{payload}.")).status_code == 401


def test_token_of_a_deleted_user_stops_working(client, database):
    user, access, _ = session_for(client)
    assert client.get(f"{AUTH}/me", headers=bearer(access)).status_code == 200
    with Session(database) as session:
        session.get(User, uuid.UUID(user["user_id"])).is_deleted = True
        session.commit()

    assert client.get(f"{AUTH}/me", headers=bearer(access)).status_code == 401


# 3. Credentials sent through the wrong channel
def test_access_token_in_the_query_string_is_not_accepted(client):
    _, access, _ = session_for(client)

    assert client.get(f"{AUTH}/me", params={"access_token": access, "token": access}).status_code == 401


def test_access_token_in_a_cookie_is_not_accepted(client):
    _, access, _ = session_for(client)

    assert client.get(f"{AUTH}/me", headers={"Cookie": f"access_token={access}"}).status_code == 401


def test_refresh_token_cannot_be_used_as_bearer(client):
    _, _, refresh = session_for(client)

    assert client.get(f"{AUTH}/me", headers=bearer(refresh)).status_code == 401


def test_access_token_cannot_be_used_as_refresh_cookie(client):
    _, access, _ = session_for(client)

    assert client.post(f"{AUTH}/refresh", headers=cookie(access)).status_code == 401


# 4. Refresh cookie and session lifetime
def test_refresh_without_cookie_is_401(client):
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_refresh_with_garbage_cookie_is_401(client):
    assert client.post(f"{AUTH}/refresh", headers=cookie("garbage")).status_code == 401


def test_refresh_cookie_stops_working_after_logout(client):
    _, _, refresh = session_for(client)
    rotated = client.post(f"{AUTH}/refresh", headers=cookie(refresh))
    assert rotated.status_code == 200
    refresh = refresh_cookie(rotated)
    client.cookies.clear()

    assert client.post(f"{AUTH}/logout", headers=cookie(refresh)).status_code == 204

    assert client.post(f"{AUTH}/refresh", headers=cookie(refresh)).status_code == 401


def test_refresh_cookie_stops_working_after_password_change(client):
    user, access, refresh = session_for(client)
    body = {"current_password": user["password"], "new_password": NEW_PASSWORD}
    assert client.post(f"{AUTH}/change-password", json=body, headers=bearer(access)).status_code == 204
    client.cookies.clear()

    assert client.post(f"{AUTH}/refresh", headers=cookie(refresh)).status_code == 401


def test_refresh_cookie_is_locked_down_and_not_in_the_response_body(client):
    user = register(client)

    res = log_in(client, user)

    cookies = [h.lower() for h in res.headers.get_list("set-cookie") if h.startswith("refresh_token=")]
    assert len(cookies) == 1
    for attribute in ("httponly", "samesite=strict", "secure", "path=/api/v1/auth"):
        assert attribute in cookies[0]
    assert "refresh_token" not in res.json()


def test_password_change_with_the_wrong_current_password_is_refused(client):
    user, access, _ = session_for(client)
    body = {"current_password": WRONG_PASSWORD, "new_password": NEW_PASSWORD}

    res = client.post(f"{AUTH}/change-password", json=body, headers=bearer(access))

    assert res.status_code == 422
    assert log_in(client, user).status_code == 200  # the old password still works
    assert log_in(client, user, NEW_PASSWORD).status_code == 401


def test_password_change_to_a_weak_password_is_refused(client):
    user, access, _ = session_for(client)

    res = client.post(
        f"{AUTH}/change-password",
        json={"current_password": user["password"], "new_password": "short1"},
        headers=bearer(access),
    )

    assert res.status_code == 422
    assert log_in(client, user).status_code == 200


# 5. Privilege escalation through mass assignment
@pytest.mark.parametrize(
    "extra",
    [{"role": "admin"}, {"role": "priest"}, {"user_id": str(uuid.uuid4())}, {"is_deleted": True}],
    ids=["admin", "priest", "user-id", "is-deleted"],
)
def test_registration_refuses_server_controlled_fields(client, database, extra):
    payload = {"username": "attacker", "email": "attacker@example.com", "password": PASSWORD, **extra}

    res = client.post(f"{AUTH}/register", json=payload)

    assert res.status_code == 422
    with Session(database) as session:
        assert session.scalars(select(User)).all() == []


def test_profile_update_cannot_change_role(client, database):
    user, access, _ = session_for(client)

    res = client.patch(f"{AUTH}/me", json={"role": "admin", "first_name": "Ольга"}, headers=bearer(access))

    assert res.status_code == 200
    assert role_of(database, user["user_id"]) == "parishioner"


def test_profile_update_cannot_change_identity_fields(client):
    user, access, _ = session_for(client)
    before = client.get(f"{AUTH}/me", headers=bearer(access)).json()
    attack = {"user_id": str(uuid.uuid4()), "email": "attacker@example.com", "username": "attacker"}

    client.patch(f"{AUTH}/me", json=attack, headers=bearer(access))

    after = client.get(f"{AUTH}/me", headers=bearer(access)).json()
    assert after["user_id"] == before["user_id"] == user["user_id"]
    assert after["email"] == user["email"]
    assert after["username"] == user["username"]


# 6. Roles: only an admin may change roles
def test_role_change_without_a_token_is_401(client):
    target = register(client)

    res = client.patch(ROLE.format(target["user_id"]), json={"role": "admin"})

    assert res.status_code == 401


@pytest.mark.parametrize("own_role", ["parishioner", "priest"])
def test_non_admin_cannot_promote_themselves(client, database, own_role):
    user, access, _ = session_for(client)
    set_role(database, user["user_id"], own_role)

    res = client.patch(ROLE.format(user["user_id"]), json={"role": "admin"}, headers=bearer(access))

    assert res.status_code == 403
    assert role_of(database, user["user_id"]) == own_role


def test_non_admin_cannot_change_someone_elses_role(client, database):
    _, access, _ = session_for(client)
    victim = register(client)

    res = client.patch(ROLE.format(victim["user_id"]), json={"role": "priest"}, headers=bearer(access))

    assert res.status_code == 403
    assert role_of(database, victim["user_id"]) == "parishioner"


def test_demoted_admin_loses_the_rights_with_the_same_token(client, database):
    admin, access, _ = session_for(client)
    target = register(client)
    set_role(database, admin["user_id"], "admin")
    promote = client.patch(ROLE.format(target["user_id"]), json={"role": "priest"}, headers=bearer(access))
    assert promote.status_code == 200

    set_role(database, admin["user_id"], "parishioner")
    res = client.patch(ROLE.format(target["user_id"]), json={"role": "admin"}, headers=bearer(access))

    assert res.status_code == 403
    assert role_of(database, target["user_id"]) == "priest"


def test_admin_cannot_set_an_unknown_role(client, database):
    admin, access, _ = session_for(client)
    target = register(client)
    set_role(database, admin["user_id"], "admin")

    res = client.patch(ROLE.format(target["user_id"]), json={"role": "superuser"}, headers=bearer(access))

    assert res.status_code == 422
    assert role_of(database, target["user_id"]) == "parishioner"


# 7. Login abuse
def test_login_does_not_reveal_whether_the_account_exists(client):
    user = register(client)

    wrong_password = log_in(client, user, WRONG_PASSWORD)
    unknown_email = client.post(f"{AUTH}/login", json={"email": "nobody@example.com", "password": WRONG_PASSWORD})

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_repeated_wrong_passwords_block_even_the_right_one(client):
    user = register(client)
    for _ in range(4):
        assert log_in(client, user, WRONG_PASSWORD).status_code == 401
    assert log_in(client, user, WRONG_PASSWORD).status_code == 423

    res = log_in(client, user)

    assert res.status_code == 423
    assert int(res.headers["retry-after"]) > 0
    assert "access_token" not in res.text


def test_blocking_one_account_does_not_block_another(client):
    victim, other = register(client), register(client)
    for _ in range(5):
        log_in(client, victim, WRONG_PASSWORD)

    assert log_in(client, victim).status_code == 423
    assert log_in(client, other).status_code == 200


@pytest.mark.parametrize(
    "email",
    ["' OR '1'='1", "admin@example.com' --", "x@example.com'; DROP TABLE users; --"],
    ids=["or-true", "comment-out", "drop-table"],
)
def test_sql_injection_in_login_does_not_log_anyone_in(client, email):
    user = register(client)

    res = client.post(f"{AUTH}/login", json={"email": email, "password": "' OR '1'='1"})

    assert res.status_code == 401
    assert "access_token" not in res.text
    assert log_in(client, user).status_code == 200  # the users table is intact


@pytest.mark.parametrize(
    "password",
    [None, 123, ["a"], {"$ne": ""}, "x" * 100_000],
    ids=["null", "number", "list", "object", "huge"],
)
def test_login_with_a_malformed_password_is_422_not_500(client, password):
    user = register(client)

    res = client.post(f"{AUTH}/login", json={"email": user["email"], "password": password})

    assert res.status_code == 422


def test_duplicate_email_in_other_case_is_409(client):
    user = register(client)
    tag = uuid.uuid4().hex[:10]

    res = client.post(
        f"{AUTH}/register", json={"username": f"user_{tag}", "email": user["email"].upper(), "password": PASSWORD}
    )

    assert res.status_code == 409


def test_duplicate_username_in_other_case_is_409(client):
    user = register(client)
    tag = uuid.uuid4().hex[:10]

    payload = {"username": user["username"].upper(), "email": f"user{tag}@example.com", "password": PASSWORD}

    res = client.post(f"{AUTH}/register", json=payload)

    assert res.status_code == 409


# 8. Leaks and isolation between accounts
def test_registration_and_profile_never_contain_password_data(client):
    tag = uuid.uuid4().hex[:10]
    payload = {"username": f"user_{tag}", "email": f"user{tag}@example.com", "password": PASSWORD}

    created = client.post(f"{AUTH}/register", json=payload)
    access = client.post(f"{AUTH}/login", json={"email": payload["email"], "password": PASSWORD}).json()["access_token"]
    profile = client.get(f"{AUTH}/me", headers=bearer(access))

    for res in (created, profile):
        assert not {"password", "password_hash", "hashed_password"} & set(res.json())
        assert PASSWORD not in res.text


def test_validation_error_does_not_echo_the_password(client):
    tag = uuid.uuid4().hex[:10]
    secret = "short1"

    res = client.post(
        f"{AUTH}/register", json={"username": f"user_{tag}", "email": f"user{tag}@example.com", "password": secret}
    )

    assert res.status_code == 422
    assert secret not in res.text


def test_passwords_never_reach_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    user = register(client)
    log_in(client, user, WRONG_PASSWORD)
    res = log_in(client, user)
    body = {"current_password": user["password"], "new_password": NEW_PASSWORD}
    client.post(f"{AUTH}/change-password", json=body, headers=bearer(res.json()["access_token"]))

    for secret in (PASSWORD, WRONG_PASSWORD, NEW_PASSWORD, res.json()["access_token"]):
        assert secret not in caplog.text


def test_each_user_sees_only_their_own_profile(client):
    first, first_access, _ = session_for(client)
    second, second_access, _ = session_for(client)

    assert client.get(f"{AUTH}/me", headers=bearer(first_access)).json()["email"] == first["email"]
    assert client.get(f"{AUTH}/me", headers=bearer(second_access)).json()["email"] == second["email"]


def test_a_foreign_origin_gets_no_cors_permission_on_a_real_request(client):
    user = register(client)

    res = client.post(
        f"{AUTH}/login", json={"email": user["email"], "password": PASSWORD}, headers={"Origin": EVIL_ORIGIN}
    )

    assert "access-control-allow-origin" not in res.headers
