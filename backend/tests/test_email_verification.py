"""Email verification: the link, its token, the letter and the limit of repeated letters."""
import smtplib
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.api import auth as auth_api
from backend.app.core import security
from backend.app.create_admin import create_admin
from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.services import mail

AUTH = "/api/v1/auth"
ACCOUNT = {"email": "olga@example.com", "password": "Str0ngPass!"}
client = TestClient(app, base_url="https://testserver")


@pytest.fixture(autouse=True)
def letters(monkeypatch):
    """A fresh database; returns the (address, token) pairs that would have been mailed."""
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)

    def override_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(auth_api, "send_verification_email", lambda address, token: sent.append((address, token)))
    app.dependency_overrides[get_db] = override_db
    yield sent
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def signed_in() -> dict:
    assert client.post(f"{AUTH}/register", json={"username": "olga", **ACCOUNT}).json()["email_verified"] is False
    return {"Authorization": f"Bearer {client.post(f'{AUTH}/login', json=ACCOUNT).json()['access_token']}"}


def verify(token: str) -> int:
    return client.post(f"{AUTH}/verify-email", json={"token": token}).status_code


def is_verified(headers: dict) -> bool:
    return client.get(f"{AUTH}/me", headers=headers).json()["email_verified"]


def test_the_mailed_link_verifies_the_address_and_may_be_opened_twice(letters):
    headers = signed_in()
    [(address, token)] = letters
    assert address == ACCOUNT["email"]
    assert verify(token) == 204 and is_verified(headers)
    assert verify(token) == 204


def test_expired_forged_and_foreign_tokens_are_400(letters, monkeypatch):
    headers = signed_in()
    access = headers["Authorization"].removeprefix("Bearer ")
    user_id = uuid.UUID(client.get(f"{AUTH}/me", headers=headers).json()["user_id"])
    with monkeypatch.context() as patch:
        patch.setattr(security, "EMAIL_TOKEN_LIFETIME", timedelta(seconds=-1))
        expired = security.create_email_token(user_id)
    for token in ("", "abc", letters[0][1][:-3] + "abc", access, expired, security.create_email_token(uuid.uuid4())):
        assert verify(token) == 400
    assert not is_verified(headers)


def test_the_mailed_token_is_not_an_access_token(letters):
    signed_in()
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {letters[0][1]}"}).status_code == 401


def test_resend_is_limited_and_silent_for_a_verified_address(letters):
    headers = signed_in()
    url = f"{AUTH}/resend-verification"
    assert client.post(url).status_code == 401
    assert client.post(url, headers=headers).status_code == 204
    limited = client.post(url, headers=headers)
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    assert len(letters) == 2
    assert verify(letters[1][1]) == 204
    assert client.post(url, headers=headers).status_code == 204 and len(letters) == 2


def test_admin_from_the_command_line_is_verified():
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)
    with Session(engine) as session:
        assert create_admin(session, "admin@example.com", "admin", "Str0ngPass!").email_verified


class FakeSmtp:
    def __init__(self, host, port, **_):
        self.calls, FakeSmtp.last = [(host, port)], self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def starttls(self, context):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append((user, password))

    def send_message(self, message):
        self.message = message


def test_letter_goes_over_tls_before_the_password(monkeypatch):
    for name, value in {"SMTP_HOST": "smtp.test", "SMTP_USER": "bot@church.test", "SMTP_PASSWORD": "secret",
                        "FRONTEND_URL": "https://church.test/"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    mail.send_verification_email("olga@example.com", "TOKEN")
    smtp = FakeSmtp.last
    assert smtp.calls == [("smtp.test", 587), "starttls", ("bot@church.test", "secret")]
    assert smtp.message["To"] == "olga@example.com"
    assert "https://church.test/verify-email#TOKEN" in smtp.message.get_content()


def test_mail_failure_is_logged_without_the_address_and_does_not_raise(monkeypatch, caplog):
    def refuse(*_, **__):
        raise smtplib.SMTPRecipientsRefused({"olga@example.com": (550, b"no")})

    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    mail.send_verification_email("olga@example.com", "TOKEN")
    assert "SMTPRecipientsRefused" in caplog.text
    assert "olga@example.com" not in caplog.text and "TOKEN" not in caplog.text


def test_without_smtp_the_link_is_logged_only_in_development(monkeypatch, caplog):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    mail.send_verification_email("olga@example.com", "TOKEN")
    assert "TOKEN" not in caplog.text
    monkeypatch.setenv("ENVIRONMENT", "development")
    mail.send_verification_email("olga@example.com", "TOKEN")
    assert "/verify-email#TOKEN" in caplog.text
