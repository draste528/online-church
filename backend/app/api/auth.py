"""Accounts: registration, login, rotating refresh cookie, profile and password change (BE-006).

Every endpoint here shares one per-IP rate limit (AUTH_RATE_LIMIT_PER_MINUTE, 429). Logs carry user ids
and results only: never passwords, hashes, tokens or email addresses.
"""
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, ValidationInfo, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import login_lock_minutes, login_max_attempts
from ..core.security import (
    REFRESH_COOKIE,
    auth_rate_limit,
    claim_refresh_token,
    clear_refresh_cookie,
    create_access_token,
    create_email_token,
    decode_email_token,
    find_refresh_token,
    get_current_user,
    hash_password,
    issue_refresh_token,
    lock_seconds_left,
    locked_error,
    password_problem,
    revoke_family,
    revoke_user_sessions,
    utcnow,
    verification_rate_limiter,
    verify_password,
)
from ..db import get_db
from ..models import User
from ..services.mail import send_verification_email
from .responses import errors

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/v1/auth", tags=["Auth"], dependencies=[Depends(auth_rate_limit)], responses=errors(429, 503)
)

INVALID_CREDENTIALS = "Неверный email или пароль."
SESSION_ENDED = "Сессия истекла. Войдите снова."
USER_EXISTS = "Пользователь с таким email или именем уже существует."

MIN_AGE = 14  # birth_year is accepted from 1900 to (current year - MIN_AGE)


def normalize_email(value: str) -> str:
    return value.strip().lower()


def _blank_to_none(value):
    """Forms send "" for an untouched field: store it as NULL, not as an empty string."""
    if isinstance(value, str):
        return value.strip() or None
    return value


Blank = BeforeValidator(_blank_to_none)
Name = Annotated[Annotated[str, Field(max_length=100)] | None, Blank]
City = Annotated[Annotated[str, Field(max_length=80)] | None, Blank]
Utm = Annotated[Annotated[str, Field(max_length=100)] | None, Blank]
Language = Annotated[Literal["ru", "en", "be"] | None, Blank]

RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


def domain_of(value: str) -> str | None:
    """'https://Www.Example.com:443/path?q=1' -> 'www.example.com'. Anything that is not a host name -> None:
    a broken referrer is analytics noise and must not block a registration."""
    try:
        host = urlsplit(value if "//" in value else "//" + value).hostname
    except ValueError:
        return None
    if not host or len(host) > 255 or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    return host


class ProfileFields(BaseModel):
    """Fields a user fills in at registration and may change later in the cabinet (PATCH /me)."""

    first_name: Name = None
    last_name: Name = None
    city: City = None
    birth_year: int | None = None
    preferred_language: Language = None

    @field_validator("birth_year")
    @classmethod
    def plausible_birth_year(cls, value: int | None) -> int | None:
        latest = date.today().year - MIN_AGE
        if value is not None and not 1900 <= value <= latest:
            raise ValueError(f"Год рождения: от 1900 до {latest}.")
        return value


class RegisterIn(ProfileFields):
    # Unknown fields such as "role" or "is_deleted" are a 422 (mass assignment): everyone is a parishioner.
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr = Field(max_length=255)
    password: str  # declared after username and email: its validator compares against them
    analytics_consent: bool = False
    acquisition_source: Annotated[Literal["friends", "search", "social", "parish", "other"] | None, Blank] = None
    utm_source: Utm = None
    utm_medium: Utm = None
    utm_campaign: Utm = None
    referrer_domain: Annotated[Annotated[str, Field(max_length=2048)] | None, Blank] = None
    device_type: Annotated[Literal["mobile", "tablet", "desktop"] | None, Blank] = None

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str, info: ValidationInfo) -> str:
        problem = password_problem(value, info.data.get("email"), info.data.get("username"))
        if problem:
            raise ValueError(problem)
        return value

    @field_validator("preferred_language")
    @classmethod
    def default_language(cls, value: str | None) -> str:
        return value or "ru"

    @field_validator("referrer_domain")
    @classmethod
    def keep_domain_only(cls, value: str | None) -> str | None:
        return domain_of(value) if value else None


class ProfileIn(ProfileFields):
    """PATCH /me. Other fields (role, email, username, ...) are ignored. A missing field stays unchanged."""

    analytics_consent: bool | None = None


class LoginIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=1024)


class VerifyEmailIn(BaseModel):
    token: str = Field(max_length=2048)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    username: str
    email: str
    first_name: str | None
    last_name: str | None
    role: str
    email_verified: bool
    analytics_consent: bool
    birth_year: int | None
    city: str | None
    preferred_language: str | None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str


def field_error(field: str, message: str) -> HTTPException:
    """A 422 shaped like a validation error, so the frontend shows it under the field."""
    return HTTPException(status_code=422, detail=[{"loc": ["body", field], "msg": message, "type": "value_error"}])


def drop_demographics_without_consent(user: User) -> None:
    """Birth year and city are kept only with analytics consent (ck_users_demographics_consent)."""
    if not user.analytics_consent:
        user.birth_year = None
        user.city = None


def token_reply(user: User) -> TokenOut:
    token, expires_in = create_access_token(user)
    return TokenOut(access_token=token, expires_in=expires_in, role=user.role)


def session_ended() -> JSONResponse:
    """401 for /refresh that also deletes the cookie, so the browser stops sending a dead token."""
    response = JSONResponse({"detail": SESSION_ENDED}, status_code=401)
    clear_refresh_cookie(response)
    return response


def user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def ensure_not_locked(db: Session, user: User, now: datetime) -> None:
    """423 while the account is locked. An expired lock is lifted and the failure count starts over."""
    seconds = lock_seconds_left(user, now)
    if seconds:
        log.info("login locked: user=%s", user.user_id)
        raise locked_error(seconds)
    if user.locked_until is not None:
        user.locked_until = None
        user.failed_login_attempts = 0
        db.flush()  # before record_failure increments the counter in SQL


def record_failure(db: Session, user: User, now: datetime) -> None:
    """Count a wrong password and commit. The LOGIN_MAX_ATTEMPTS-th failure in a row locks the account
    for LOGIN_LOCK_MINUTES and answers 423 right away."""
    # Incremented in SQL, so parallel guesses cannot overwrite each other's count.
    user.failed_login_attempts = User.failed_login_attempts + 1
    db.flush()
    if user.failed_login_attempts >= login_max_attempts():
        user.locked_until = now + timedelta(minutes=login_lock_minutes())
        db.commit()
        log.warning("login locked: user=%s after %d failures", user.user_id, user.failed_login_attempts)
        raise locked_error(login_lock_minutes() * 60)
    db.commit()


@router.post("/register", response_model=UserOut, status_code=201, responses=errors(409))
def register(payload: RegisterIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Register a parishioner. Email and username are unique ignoring case. Answers with the /me profile.
    A letter with a verification link is sent after the response."""
    taken = db.scalar(
        select(User.user_id).where(
            or_(User.email == payload.email, func.lower(User.username) == payload.username.lower())
        )
    )
    if taken:
        raise HTTPException(status_code=409, detail=USER_EXISTS)

    user = User(
        **payload.model_dump(exclude={"password"}),
        password_hash=hash_password(payload.password),
        role="parishioner",
    )
    drop_demographics_without_consent(user)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # a concurrent registration with the same email/username won the race
        db.rollback()
        raise HTTPException(status_code=409, detail=USER_EXISTS) from None
    log.info("register ok: user=%s", user.user_id)
    background.add_task(send_verification_email, user.email, create_email_token(user.user_id))
    return user


@router.post("/verify-email", status_code=204, responses=errors(400))
def verify_email(payload: VerifyEmailIn, db: Session = Depends(get_db)):
    """Confirm the address with the token of the emailed link (valid for 24 hours). No access token needed."""
    user_id = decode_email_token(payload.token)
    user = db.get(User, user_id) if user_id else None
    if user is None or user.is_deleted:
        raise HTTPException(status_code=400, detail="Ссылка недействительна или устарела. Запросите новую.")
    if not user.email_verified:
        user.email_verified_at = utcnow()
        db.commit()
        log.info("email verified: user=%s", user.user_id)


@router.post("/resend-verification", status_code=204, responses=errors(401))
def resend_verification(background: BackgroundTasks, user: User = Depends(get_current_user)):
    """Send the verification letter again, at most once a minute. Does nothing for a verified address."""
    if user.email_verified:
        return
    wait = verification_rate_limiter.hit(str(user.user_id), limit=1)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Письмо уже отправлено. Попробуйте через минуту.",
            headers={"Retry-After": str(wait)},
        )
    background.add_task(send_verification_email, user.email, create_email_token(user.user_id))


@router.post("/login", response_model=TokenOut, responses=errors(401, 423))
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Exchange email and password for an access token; the refresh token goes to an HttpOnly cookie.
    Wrong email or password: 401. Too many failures in a row: the account is locked (423)."""
    user = db.scalar(select(User).where(User.email == normalize_email(payload.email)))
    if user is None or user.is_deleted:
        verify_password(payload.password, None)  # same time as a real check
        log.info("login failed: user=-")
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)

    now = utcnow()
    ensure_not_locked(db, user, now)
    ok, new_hash = verify_password(payload.password, user.password_hash)
    if not ok:
        record_failure(db, user, now)
        log.info("login failed: user=%s", user.user_id)
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)

    if new_hash:  # a bcrypt hash from before BE-006 becomes Argon2id
        user.password_hash = new_hash
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = user.last_seen = now
    issue_refresh_token(db, response, user.user_id, user_agent=user_agent(request))
    db.commit()
    log.info("login ok: user=%s", user.user_id)
    return token_reply(user)


@router.post("/refresh", response_model=TokenOut, responses=errors(401))
def refresh(request: Request, response: Response, refresh_token: RefreshCookie = None, db: Session = Depends(get_db)):
    """A new access token and a new refresh cookie for the current one (rotation). The presented token is
    revoked; presenting a revoked token again means it was stolen: every token of that login is revoked."""
    row = find_refresh_token(db, refresh_token)
    if row is None:
        return session_ended()
    now = utcnow()
    if row.revoked_at is not None or not claim_refresh_token(db, row):
        revoke_family(db, row.family_id)
        db.commit()
        log.warning("refresh token reuse: user=%s, all sessions of this login revoked", row.user_id)
        return session_ended()
    user = db.get(User, row.user_id)
    if row.expires_at <= now or user is None or user.is_deleted:
        db.commit()  # keeps the token revoked
        return session_ended()

    issue_refresh_token(db, response, user.user_id, family_id=row.family_id, user_agent=user_agent(request))
    user.last_seen = now
    db.commit()
    return token_reply(user)


@router.post("/logout", status_code=204)
def logout(response: Response, refresh_token: RefreshCookie = None, db: Session = Depends(get_db)):
    """Revoke the refresh token behind the cookie and delete the cookie. Works without an access token."""
    row = find_refresh_token(db, refresh_token)
    if row is not None and row.revoked_at is None:
        row.revoked_at = utcnow()
        db.commit()
        log.info("logout: user=%s", row.user_id)
    clear_refresh_cookie(response)


@router.get("/me", response_model=UserOut, responses=errors(401))
def me(user: User = Depends(get_current_user)):
    """The profile of the token's owner (any role)."""
    return user


@router.patch("/me", response_model=UserOut, responses=errors(401))
def update_me(payload: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Change name, city, birth year, language or analytics consent. Withdrawn consent erases birth year and city."""
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("analytics_consent") is None:
        changes.pop("analytics_consent", None)
    for field, value in changes.items():
        setattr(user, field, value)
    drop_demographics_without_consent(user)
    db.commit()
    return user


@router.post("/change-password", status_code=204, responses=errors(401, 423))
def change_password(
    payload: ChangePasswordIn,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Set a new password. Every refresh token of the user is revoked (all devices are logged out);
    this browser gets a fresh cookie. Wrong current passwords count towards the login lockout."""
    now = utcnow()
    ensure_not_locked(db, user, now)
    ok, _ = verify_password(payload.current_password, user.password_hash)
    if not ok:
        record_failure(db, user, now)
        log.info("change password failed: user=%s", user.user_id)
        raise field_error("current_password", "Неверный текущий пароль.")
    problem = password_problem(payload.new_password, user.email, user.username)
    if problem:
        raise field_error("new_password", problem)

    user.password_hash = hash_password(payload.new_password)
    user.failed_login_attempts = 0
    revoke_user_sessions(db, user.user_id)
    issue_refresh_token(db, response, user.user_id, user_agent=user_agent(request))
    db.commit()
    log.info("change password ok: user=%s, all sessions revoked", user.user_id)
