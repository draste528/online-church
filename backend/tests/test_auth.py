"""Accounts and authorization (BE-001, BE-006): smoke tests of the contract in docs/API.md.

TODO(Anton): full set for TE-003, e.g. LOGIN_MAX_ATTEMPTS / LOGIN_LOCK_MINUTES / PASSWORD_MIN_LENGTH set
via env, lock message minutes, parallel /refresh with one cookie, refresh after REFRESH_TOKEN_DAYS, bcrypt
hash upgraded to Argon2id at login, user_id on orders and donations (guest, logged in, bad token -> 401),
the create_admin command, Retry-After values, logs without email/password/tokens.
"""
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import cors_origins, jwt_secret
from backend.app.core.security import TOKEN_AUDIENCE, TOKEN_ISSUER
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import RefreshToken, User


def browser() -> TestClient:
    """A client with its own cookie jar. https, so the cookie also comes back with COOKIE_SECURE=true."""
    return TestClient(app, base_url="https://testserver")


client = browser()

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
CHANGE_PASSWORD = "/api/v1/auth/change-password"
PASSWORD = "Str0ngPass!"
WRONG = "Wr0ngPass!"


@pytest.fixture(autouse=True)
def database():
    """A fresh in-memory SQLite database and an empty cookie jar for every test."""
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)

    def override_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    client.cookies.clear()
    yield engine
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def register(username="olga", email="olga@example.com", password=PASSWORD, **extra):
    return client.post(REGISTER, json={"username": username, "email": email, "password": password, **extra})


def login(email="olga@example.com", password=PASSWORD):
    return client.post(LOGIN, json={"email": email, "password": password})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def token_for(email="olga@example.com", password=PASSWORD) -> str:
    res = login(email, password)
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def set_role(engine, email: str, role: str) -> None:
    with Session(engine) as session:
        session.scalars(select(User).where(User.email == email)).one().role = role
        session.commit()


def forge(payload: dict, secret: str | None = None, algorithm="HS256") -> str:
    return jwt.encode(payload, secret or jwt_secret(), algorithm=algorithm)


# --- configuration ---------------------------------------------------------------------------------


def test_missing_jwt_secret_stops_startup_in_production(monkeypatch):
    monkeypatch.delenv("JWT_SECRET")
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        with TestClient(app):
            pass


def test_missing_jwt_secret_in_development_uses_a_random_one(monkeypatch):
    monkeypatch.delenv("JWT_SECRET")
    assert len(jwt_secret()) >= 32
    assert jwt_secret() == jwt_secret()  # stable within the process


def test_short_jwt_secret_is_rejected(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "secret")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        jwt_secret()


# --- registration ----------------------------------------------------------------------------------


def test_register_creates_a_parishioner():
    res = register()
    assert res.status_code == 201
    body = res.json()
    assert body["username"] == "olga" and body["role"] == "parishioner"
    uuid.UUID(body["user_id"])


@pytest.mark.parametrize("field", [{"role": "admin"}, {"is_deleted": True}, {"failed_login_attempts": 0}])
def test_register_refuses_fields_outside_the_form(field):
    res = register(**field)
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == ["body", next(iter(field))]


def test_register_answers_with_the_me_profile():
    profile = {"first_name": "Ольга", "city": "Минск", "birth_year": 1990, "preferred_language": "be"}
    body = register(analytics_consent=True, **profile).json()
    assert body == client.get(ME, headers=auth(token_for())).json()
    assert body["first_name"] == "Ольга" and body["email"] == "olga@example.com"
    assert (body["analytics_consent"], body["city"], body["birth_year"], body["preferred_language"]) == (
        True,
        "Минск",
        1990,
        "be",
    )
    assert "utm_source" not in body and "password_hash" not in body


def stored_user(engine) -> User:
    with Session(engine) as session:
        return session.scalars(select(User)).one()


def test_registration_analytics_fields_are_stored(database):
    res = register(
        analytics_consent=True,
        acquisition_source="parish",
        utm_source="vk",
        utm_medium="social",
        utm_campaign="easter",
        referrer_domain="https://WWW.Example.COM:443/path/page?q=1#top",
        device_type="mobile",
    )
    assert res.status_code == 201, res.text
    user = stored_user(database)
    assert (user.acquisition_source, user.utm_source, user.utm_medium, user.utm_campaign) == (
        "parish",
        "vk",
        "social",
        "easter",
    )
    assert user.referrer_domain == "www.example.com" and user.device_type == "mobile"


@pytest.mark.parametrize(
    ("raw", "domain"),
    [("example.com/news", "example.com"), ("HTTP://Sub.Example.org", "sub.example.org"), ("not a domain", None)],
)
def test_referrer_is_cut_to_the_domain(database, raw, domain):
    assert register(referrer_domain=raw).status_code == 201
    assert stored_user(database).referrer_domain == domain


def test_demographics_are_dropped_without_consent(database):
    body = register(city="Минск", birth_year=1990, preferred_language="en", acquisition_source="friends").json()
    assert body["analytics_consent"] is False and body["city"] is None and body["birth_year"] is None
    user = stored_user(database)
    assert user.city is None and user.birth_year is None
    assert user.preferred_language == "en" and user.acquisition_source == "friends"  # not demographics


def test_empty_form_fields_are_stored_as_null(database):
    assert register(first_name="", last_name="  ", acquisition_source="").status_code == 201
    user = stored_user(database)
    assert user.first_name is None and user.last_name is None and user.acquisition_source is None


@pytest.mark.parametrize(
    "extra",
    [
        {"birth_year": 1899},
        {"birth_year": datetime.now().year - 13},
        {"city": "x" * 81},
        {"acquisition_source": "tv"},
        {"preferred_language": "de"},
        {"device_type": "watch"},
        {"utm_source": "x" * 101},
    ],
)
def test_invalid_profile_fields_are_422(extra):
    res = register(analytics_consent=True, **extra)
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == ["body", next(iter(extra))]


def test_youngest_allowed_birth_year_is_accepted():
    assert register(analytics_consent=True, birth_year=datetime.now().year - 14).status_code == 201


def test_demographics_consent_is_enforced_by_the_database(database):
    with Session(database) as session:
        session.add(User(username="x1", email="x1@example.com", password_hash="h", city="Минск"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_register_stores_password_hash_not_password(database):
    register()
    with Session(database) as session:
        stored = session.scalars(select(User)).one().password_hash
    assert PASSWORD not in stored and stored.startswith("$argon2id$")


def test_email_is_stored_lower_case_and_unique_ignoring_case(database):
    assert register(email="  Olga@Example.COM ").status_code == 201
    with Session(database) as session:
        assert session.scalars(select(User.email)).one() == "olga@example.com"
    res = register(username="other", email="olga@example.com")
    assert res.status_code == 409
    assert login(email="OLGA@example.com").status_code == 200


def test_username_is_unique_ignoring_case():
    register()
    assert register(username="OLGA", email="other@example.com").status_code == 409


def test_database_rejects_usernames_differing_only_in_case(database):
    # What a race between two concurrent sign-ups would do, past the application's own check.
    with Session(database) as session:
        session.add(User(username="Olga", email="a@example.com", password_hash="h"))
        session.commit()
        session.add(User(username="olga", email="b@example.com", password_hash="h"))
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize(
    "password",
    [
        "qwerty",  # too short
        "Abcdefg12",  # 9 characters
        "passwordpassword",  # no digit
        "1234567890",  # no letter
        "a1" + "x" * 127,  # 129 characters
    ],
)
def test_weak_or_too_long_password_is_rejected(password):
    res = register(password=password)
    assert res.status_code == 422
    assert "Пароль" in res.json()["detail"][0]["msg"]


@pytest.mark.parametrize(
    ("username", "email", "password"),
    [("olga", "olga2026@example.com", "OLGA2026@example.com"), ("olga2026ab", "olga@example.com", "Olga2026AB")],
)
def test_password_equal_to_email_or_username_is_rejected(username, email, password):
    res = register(username=username, email=email, password=password)
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == ["body", "password"]


def test_128_character_password_is_accepted():
    password = "Пароль1" + "я" * 121  # no byte limit with Argon2
    assert register(password=password).status_code == 201
    assert login(password=password).status_code == 200


@pytest.mark.parametrize("password", ["qwerty123456", "Password123", "1q2w3e4r5t6y"])
def test_common_password_is_rejected_ignoring_case(password):
    res = register(password=password.upper())
    assert res.status_code == 422
    assert "распространён" in res.json()["detail"][0]["msg"]


@pytest.mark.parametrize("username", ["o l g a", "ольга", "ol", "o" * 31])
def test_bad_username_is_rejected(username):
    assert register(username=username).status_code == 422


# --- login -----------------------------------------------------------------------------------------


def test_login_returns_token_and_role():
    register()
    body = login().json()
    assert body["token_type"] == "bearer" and body["role"] == "parishioner"
    assert body["expires_in"] == 15 * 60
    assert client.get(ME, headers=auth(body["access_token"])).json()["email"] == "olga@example.com"


def test_wrong_password_and_unknown_email_give_the_same_401():
    register()
    wrong = login(password=WRONG)
    unknown = login(email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_overlong_password_at_login_is_401_not_500():
    register()
    assert login(password="x" * 500).status_code == 401


def test_deleted_user_cannot_log_in(database):
    register()
    with Session(database) as session:
        session.scalars(select(User)).one().is_deleted = True
        session.commit()
    assert login().status_code == 401


def test_repeated_failures_lock_the_account_even_for_the_right_password():
    register()
    for _ in range(4):
        assert login(password=WRONG).status_code == 401
    assert login(password=WRONG).status_code == 423  # the fifth failure locks
    res = login()
    assert res.status_code == 423
    assert "15 мин" in res.json()["detail"] and int(res.headers["Retry-After"]) > 0


def test_lock_expires(database):
    register()
    for _ in range(5):
        login(password=WRONG)
    with Session(database) as session:
        session.scalars(select(User)).one().locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert login(password=WRONG).status_code == 401  # the count started over
    assert login().status_code == 200


def test_successful_login_resets_failure_counter():
    register()
    for _ in range(4):
        login(password=WRONG)
    assert login().status_code == 200
    for _ in range(4):
        login(password=WRONG)
    assert login().status_code == 200


def test_login_records_last_login(database):
    register()
    login()
    assert stored_user(database).last_login_at is not None


# --- token checks ----------------------------------------------------------------------------------


def test_me_without_token_is_401():
    res = client.get(ME)
    assert res.status_code == 401
    assert res.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "make_token",
    ["garbage", "other_secret", "alg_none", "expired", "no_exp", "bad_sub", "other_aud", "other_iss", "hs512"],
)
def test_invalid_tokens_are_401(make_token):
    register()
    user_id = client.get(ME, headers=auth(token_for())).json()["user_id"]
    now = datetime.now(timezone.utc)
    claims = {
        "sub": user_id,
        "role": "admin",
        "iat": now,
        "exp": now + timedelta(hours=1),
        "jti": "x",
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
    }
    token = {
        "garbage": lambda: "not-a-jwt",
        "other_secret": lambda: forge(claims, secret="another-secret-of-the-required-length-000"),
        "alg_none": lambda: jwt.encode(claims, None, algorithm="none"),
        "expired": lambda: forge({**claims, "exp": now - timedelta(seconds=1)}),
        "no_exp": lambda: forge({k: v for k, v in claims.items() if k != "exp"}),
        "bad_sub": lambda: forge({**claims, "sub": "not-a-uuid"}),
        "other_aud": lambda: forge({**claims, "aud": "someone-else"}),
        "other_iss": lambda: forge({**claims, "iss": "someone-else"}),
        "hs512": lambda: forge(claims, algorithm="HS512"),  # only JWT_ALGORITHM is accepted
    }[make_token]()
    assert client.get(ME, headers=auth(token)).status_code == 401


def test_forged_claims_with_the_right_secret_are_accepted_but_role_comes_from_the_database():
    """The control case for the test above: only the parts that differ make a token invalid."""
    register()
    user_id = client.get(ME, headers=auth(token_for())).json()["user_id"]
    now = datetime.now(timezone.utc)
    claims = {"sub": user_id, "role": "admin", "iat": now, "exp": now + timedelta(minutes=5), "jti": "x"}
    token = forge({**claims, "iss": TOKEN_ISSUER, "aud": TOKEN_AUDIENCE})
    assert client.get(ME, headers=auth(token)).json()["role"] == "parishioner"


def test_access_token_claims():
    register()
    claims = jwt.decode(token_for(), jwt_secret(), algorithms=["HS256"], audience=TOKEN_AUDIENCE)
    assert {"sub", "role", "iat", "exp", "jti", "iss", "aud"} <= set(claims)
    assert claims["role"] == "parishioner" and claims["iss"] == TOKEN_ISSUER


def test_token_of_deleted_user_is_rejected(database):
    register()
    token = token_for()
    with Session(database) as session:
        session.scalars(select(User)).one().is_deleted = True
        session.commit()
    assert client.get(ME, headers=auth(token)).status_code == 401


# --- roles -----------------------------------------------------------------------------------------


def role_url(user_id: str) -> str:
    return f"/api/v1/users/{user_id}/role"


def test_parishioner_and_priest_cannot_change_roles(database):
    register()
    register(username="ivan", email="ivan@example.com")
    target = client.get(ME, headers=auth(token_for("ivan@example.com"))).json()["user_id"]
    token = token_for()
    assert client.patch(role_url(target), json={"role": "admin"}, headers=auth(token)).status_code == 403
    set_role(database, "olga@example.com", "priest")
    assert client.patch(role_url(target), json={"role": "admin"}, headers=auth(token)).status_code == 403


def test_admin_changes_role_and_it_applies_to_existing_token(database):
    register(username="admin", email="admin@example.com")
    set_role(database, "admin@example.com", "admin")
    admin_token = token_for("admin@example.com")
    register()
    olga_token = token_for()
    olga_id = client.get(ME, headers=auth(olga_token)).json()["user_id"]

    res = client.patch(role_url(olga_id), json={"role": "priest"}, headers=auth(admin_token))
    assert res.status_code == 200 and res.json()["role"] == "priest"
    # The role is read from the database, so the token issued before the change already sees it.
    assert client.get(ME, headers=auth(olga_token)).json()["role"] == "priest"

    # Demotion works the same way: the former admin loses access immediately.
    client.patch(role_url(olga_id), json={"role": "admin"}, headers=auth(admin_token))
    set_role(database, "admin@example.com", "parishioner")
    assert client.patch(role_url(olga_id), json={"role": "priest"}, headers=auth(admin_token)).status_code == 403


def test_admin_role_change_validation(database):
    register(username="admin", email="admin@example.com")
    set_role(database, "admin@example.com", "admin")
    token = token_for("admin@example.com")
    admin_id = client.get(ME, headers=auth(token)).json()["user_id"]
    assert client.patch(role_url(admin_id), json={"role": "priest"}, headers=auth(token)).status_code == 400
    assert client.patch(role_url(uuid.uuid4()), json={"role": "priest"}, headers=auth(token)).status_code == 404
    assert client.patch(role_url(admin_id), json={"role": "superuser"}, headers=auth(token)).status_code == 422


# --- refresh cookie, logout ------------------------------------------------------------------------


def use_cookie(browser_: TestClient, token: str) -> None:
    """Replace the refresh cookie in a client's jar (the jar stores host "testserver" as "testserver.local")."""
    browser_.cookies.clear()
    browser_.cookies.set("refresh_token", token, domain="testserver.local", path="/api/v1/auth")


def set_cookie_header(res) -> str:
    return "; ".join(v for k, v in res.headers.multi_items() if k == "set-cookie")


def test_login_sets_http_only_refresh_cookie():
    register()
    cookie = set_cookie_header(login())
    assert cookie.startswith("refresh_token=")
    for flag in ("HttpOnly", "SameSite=strict", "Path=/api/v1/auth", f"Max-Age={7 * 24 * 3600}"):
        assert flag in cookie, cookie
    assert "Secure" not in cookie  # COOKIE_SECURE defaults to false outside production
    assert "refresh_token" not in login().json()  # never in the body


@pytest.mark.parametrize(("env", "secure"), [({"COOKIE_SECURE": "true"}, True), ({"ENVIRONMENT": "production"}, True)])
def test_cookie_secure_flag(monkeypatch, env, secure):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    register()
    assert ("Secure" in set_cookie_header(login())) is secure


def test_refresh_returns_new_access_token_like_login():
    register()
    login()
    old_cookie = client.cookies["refresh_token"]
    res = client.post(REFRESH)  # only the cookie, as after F5
    assert res.status_code == 200
    assert client.cookies["refresh_token"] != old_cookie  # rotated
    body = res.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "role"}
    assert body["token_type"] == "bearer" and body["role"] == "parishioner"
    assert client.get(ME, headers=auth(body["access_token"])).status_code == 200


def test_refresh_without_or_with_unknown_cookie_is_401():
    assert client.post(REFRESH).status_code == 401
    use_cookie(client, "made-up")
    assert client.post(REFRESH).status_code == 401


def test_refresh_token_is_stored_hashed(database):
    register()
    login()
    token = client.cookies["refresh_token"]
    with Session(database) as session:
        row = session.scalars(select(RefreshToken)).one()
    assert token not in row.token_hash and len(row.token_hash) == 64
    assert row.user_agent == "testclient" and row.revoked_at is None


def test_reused_refresh_token_logs_out_every_device_of_that_login():
    register()
    login()
    stolen = client.cookies["refresh_token"]
    assert client.post(REFRESH).status_code == 200  # the owner rotates; `stolen` is now revoked
    current = client.cookies["refresh_token"]

    thief = browser()
    use_cookie(thief, stolen)
    assert thief.post(REFRESH).status_code == 401
    use_cookie(client, current)
    assert client.post(REFRESH).status_code == 401  # the whole family is revoked


def test_reuse_does_not_touch_other_logins():
    register()
    login()
    other = browser()
    other.post(LOGIN, json={"email": "olga@example.com", "password": PASSWORD})
    stolen = client.cookies["refresh_token"]
    client.post(REFRESH)
    use_cookie(client, stolen)
    assert client.post(REFRESH).status_code == 401
    assert other.post(REFRESH).status_code == 200


def test_expired_refresh_token_is_401(database):
    register()
    login()
    with Session(database) as session:
        session.scalars(select(RefreshToken)).one().expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert client.post(REFRESH).status_code == 401


def test_refresh_of_deleted_user_is_401(database):
    register()
    login()
    with Session(database) as session:
        session.scalars(select(User)).one().is_deleted = True
        session.commit()
    assert client.post(REFRESH).status_code == 401


def test_logout_revokes_refresh_token_and_deletes_cookie():
    register()
    login()
    stolen = client.cookies["refresh_token"]
    res = client.post(LOGOUT)
    assert res.status_code == 204 and res.content == b""
    cookie = set_cookie_header(res)
    assert cookie.startswith("refresh_token=") and "Max-Age=0" in cookie and "Path=/api/v1/auth" in cookie
    assert client.post(REFRESH).status_code == 401
    # The revoked token is useless even if someone kept a copy of the cookie.
    use_cookie(client, stolen)
    assert client.post(REFRESH).status_code == 401


def test_logout_without_cookie_is_204():
    assert client.post(LOGOUT).status_code == 204


def test_logout_ends_only_this_session():
    register()
    login()
    other = browser()
    other.post(LOGIN, json={"email": "olga@example.com", "password": PASSWORD})
    client.post(LOGOUT)
    assert other.post(REFRESH).status_code == 200


# --- PATCH /me -------------------------------------------------------------------------------------


def patch_me(token: str, **fields):
    return client.patch(ME, json=fields, headers=auth(token))


def test_patch_me_changes_profile_and_ignores_role_and_email():
    register()
    token = token_for()
    res = patch_me(
        token,
        first_name="Ольга",
        last_name="Петрова",
        analytics_consent=True,
        city="Гродно",
        birth_year=1985,
        preferred_language="en",
        role="admin",
        email="evil@example.com",
        username="admin",
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["first_name"], body["last_name"], body["city"], body["birth_year"], body["preferred_language"]) == (
        "Ольга",
        "Петрова",
        "Гродно",
        1985,
        "en",
    )
    assert body["analytics_consent"] is True
    assert (body["role"], body["email"], body["username"]) == ("parishioner", "olga@example.com", "olga")
    assert client.get(ME, headers=auth(token)).json() == body


def test_patch_me_keeps_fields_that_are_not_sent():
    register(first_name="Ольга", analytics_consent=True, city="Минск")
    body = patch_me(token_for(), last_name="Петрова").json()
    assert body["first_name"] == "Ольга" and body["city"] == "Минск" and body["analytics_consent"] is True


def test_withdrawn_consent_erases_birth_year_and_city():
    register(analytics_consent=True, city="Минск", birth_year=1990, preferred_language="ru")
    body = patch_me(token_for(), analytics_consent=False).json()
    assert body["analytics_consent"] is False and body["city"] is None and body["birth_year"] is None
    assert body["preferred_language"] == "ru"


def test_patch_me_without_consent_does_not_store_demographics():
    register()
    body = patch_me(token_for(), city="Минск", birth_year=1990).json()
    assert body["city"] is None and body["birth_year"] is None


def test_patch_me_validates_and_needs_a_token():
    register()
    assert patch_me(token_for(), birth_year=1800).status_code == 422
    assert client.patch(ME, json={"first_name": "X"}).status_code == 401


# --- change password -------------------------------------------------------------------------------

NEW_PASSWORD = "N3wPassword!"


def change_password(token: str, current=PASSWORD, new=NEW_PASSWORD):
    return client.post(CHANGE_PASSWORD, json={"current_password": current, "new_password": new}, headers=auth(token))


def test_change_password():
    register()
    res = change_password(token_for())
    assert res.status_code == 204
    assert login().status_code == 401
    assert login(password=NEW_PASSWORD).status_code == 200


def test_change_password_with_wrong_current_password_is_422_on_that_field():
    register()
    res = change_password(token_for(), current=WRONG)
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == ["body", "current_password"]
    assert login().status_code == 200


@pytest.mark.parametrize("new", ["short1", "passwordpassword", "OLGA2026ab"])
def test_change_password_checks_the_new_password_rules(new):
    register(username="olga2026ab")
    res = change_password(token_for(), new=new)
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == ["body", "new_password"]


def test_change_password_revokes_other_sessions_but_keeps_this_one():
    register()
    other = browser()
    other.post(LOGIN, json={"email": "olga@example.com", "password": PASSWORD})
    assert change_password(token_for()).status_code == 204
    assert other.post(REFRESH).status_code == 401
    assert client.post(REFRESH).status_code == 200  # this browser got a fresh cookie


def test_change_password_guessing_locks_the_account():
    register()
    token = token_for()
    for _ in range(4):
        assert change_password(token, current=WRONG).status_code == 422
    assert change_password(token, current=WRONG).status_code == 423
    assert change_password(token).status_code == 423
    assert login().status_code == 423


def test_change_password_needs_a_token():
    assert client.post(CHANGE_PASSWORD, json={"current_password": "a", "new_password": "b"}).status_code == 401


# --- per-IP rate limit ---------------------------------------------------------------------------


def test_auth_endpoints_share_a_per_ip_rate_limit(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "3")
    assert client.post(REFRESH).status_code == 401
    assert client.post(LOGOUT).status_code == 204
    assert client.get(ME).status_code == 401
    res = login()
    assert res.status_code == 429
    assert 1 <= int(res.headers["Retry-After"]) <= 60
    assert client.get("/api/v1/items").status_code != 429  # other routes are not limited


# --- CORS ------------------------------------------------------------------------------------------

FRONTEND = "http://localhost:3000"


@pytest.mark.parametrize("path", [LOGIN, REFRESH, LOGOUT, CHANGE_PASSWORD, ME])
def test_cors_preflight_allows_the_frontend_with_credentials(path):
    res = client.options(
        path,
        headers={
            "Origin": FRONTEND,
            "Access-Control-Request-Method": "PATCH" if path == ME else "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == FRONTEND
    assert res.headers["access-control-allow-credentials"] == "true"


def test_cors_response_carries_credentials_header():
    register()
    res = client.post(LOGIN, json={"email": "olga@example.com", "password": PASSWORD}, headers={"Origin": FRONTEND})
    assert res.headers["access-control-allow-origin"] == FRONTEND
    assert res.headers["access-control-allow-credentials"] == "true"


def test_cors_rejects_other_origins():
    res = client.options(LOGIN, headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert res.status_code == 400
    assert "access-control-allow-origin" not in res.headers


def test_cors_origins_default_and_list(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert cors_origins()[0] == [FRONTEND]
    monkeypatch.setenv("CORS_ORIGINS", "http://a.example/, http://b.example")
    assert cors_origins()[0] == ["http://a.example", "http://b.example"]


def test_cors_wildcard_is_refused(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.example,*")
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        cors_origins()
