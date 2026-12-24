"""Passwords (Argon2id), access tokens (JWT), refresh tokens (rotating, in an HttpOnly cookie),
route protection by role and the per-IP rate limit of the auth endpoints.

Usage in a router:

    @router.patch("/{order_id}/status")
    def change(..., user: User = Depends(require_role("admin", "priest"))): ...

    @router.post("")
    def create(..., user: User | None = Depends(get_optional_user)): ...  # guests allowed

The access token carries the role for clients, but the server reads the role and the "deleted" flag
from the database on every request: a role change or a deletion applies at once, not when the token expires.
"""

import hashlib
import logging
import math
import re
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import (
    PASSWORD_MAX_LENGTH,
    access_token_minutes,
    auth_rate_limit_per_minute,
    cookie_secure,
    jwt_algorithm,
    jwt_secret,
    password_min_length,
    refresh_token_days,
    write_rate_limit_per_minute,
)
from ..db import get_db
from ..models import RefreshToken, User

log = logging.getLogger(__name__)

TOKEN_ISSUER = "online-church"
TOKEN_AUDIENCE = "online-church-web"
EMAIL_TOKEN_AUDIENCE = "online-church-email"  # a link from a letter is not an access token, and vice versa
EMAIL_TOKEN_LIFETIME = timedelta(hours=24)
COMMON_PASSWORDS_FILE = Path(__file__).resolve().parents[1] / "data" / "common_passwords.txt"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --- passwords ---------------------------------------------------------------------------------------

# New hashes are Argon2id. Bcrypt is only read: accounts registered before BE-006 log in as before
# and get their hash upgraded to Argon2id on that login.
_hasher = PasswordHash((Argon2Hasher(), BcryptHasher()))


def password_rules() -> str:
    return f"Пароль: от {password_min_length()} до {PASSWORD_MAX_LENGTH} символов, должен содержать букву и цифру."


PASSWORD_IDENTITY_RULE = "Пароль не должен совпадать с email или именем пользователя."
PASSWORD_COMMON_RULE = "Этот пароль слишком распространён и легко подбирается. Придумайте другой."


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    lines = COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip())


def password_problem(password: str, *identities: str | None) -> str | None:
    """The reason a new password is refused, or None. `identities` are the email and username."""
    if (
        not password_min_length() <= len(password) <= PASSWORD_MAX_LENGTH
        or not re.search(r"[^\W\d_]", password)  # a letter of any alphabet
        or not re.search(r"\d", password)
    ):
        return password_rules()
    if any(value and value.strip().lower() == password.lower() for value in identities):
        return PASSWORD_IDENTITY_RULE
    if password.lower() in common_passwords():
        return PASSWORD_COMMON_RULE
    return None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password("timing-equaliser-0")


def verify_password(password: str, password_hash: str | None) -> tuple[bool, str | None]:
    """Return (ok, new_hash). new_hash is set when the stored hash should be replaced (a bcrypt hash or
    outdated Argon2 parameters). An unknown user (password_hash=None) still costs one Argon2 check, so the
    response time does not tell whether the email is registered."""
    try:
        ok, new_hash = _hasher.verify_and_update(password, password_hash or _dummy_hash())
    except PwdlibError:  # a malformed stored hash, or a bcrypt check of a password longer than 72 bytes
        return False, None
    if password_hash is None:
        return False, None
    return ok, new_hash if ok else None


# --- access tokens -----------------------------------------------------------------------------------


def create_access_token(user: User) -> tuple[str, int]:
    """Return (token, lifetime in seconds)."""
    lifetime = timedelta(minutes=access_token_minutes())
    now = utcnow()
    payload = {
        "sub": str(user.user_id),
        "role": user.role,
        "iat": now,
        "exp": now + lifetime,
        "jti": uuid.uuid4().hex,
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
    }
    return jwt.encode(payload, jwt_secret(), algorithm=jwt_algorithm()), int(lifetime.total_seconds())


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def decode_access_token(token: str) -> uuid.UUID:
    """The user id of a valid token; 401 otherwise. Only the configured algorithm is accepted (never
    alg=none), and the issuer and audience must match."""
    try:
        payload = jwt.decode(
            token,
            jwt_secret(),
            algorithms=[jwt_algorithm()],
            audience=TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
        return uuid.UUID(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Срок действия токена истёк. Войдите снова.") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        log.warning("access token rejected: invalid")  # SEC-08; an expired one is routine and not logged
        raise _unauthorized("Недействительный токен.") from None


# --- email verification ------------------------------------------------------------------------------


def create_email_token(user_id: uuid.UUID) -> str:
    """The signed token of the verification link. Nothing is stored: opening the link twice changes nothing."""
    # shortcut: not tied to the address, add an email claim when users can change their email.
    now = utcnow()
    claims = {"sub": str(user_id), "iat": now, "exp": now + EMAIL_TOKEN_LIFETIME,
              "iss": TOKEN_ISSUER, "aud": EMAIL_TOKEN_AUDIENCE}
    return jwt.encode(claims, jwt_secret(), algorithm=jwt_algorithm())


def decode_email_token(token: str) -> uuid.UUID | None:
    """The user id of a valid link, None for a forged or expired one."""
    try:
        claims = jwt.decode(
            token,
            jwt_secret(),
            algorithms=[jwt_algorithm()],
            audience=EMAIL_TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
        return uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError):
        return None


# --- refresh tokens (HttpOnly cookie) ----------------------------------------------------------------

REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"  # the browser sends it only to the auth endpoints
USER_AGENT_MAX_LENGTH = 200


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_refresh_token(
    db: Session,
    response: Response,
    user_id: uuid.UUID,
    family_id: uuid.UUID | None = None,
    user_agent: str | None = None,
) -> None:
    """Store the hash of a new refresh token and put the token itself in the cookie. A new login starts
    a new family; /refresh passes the family of the token it replaces. Caller commits."""
    token = secrets.token_urlsafe(48)
    lifetime = timedelta(days=refresh_token_days())
    now = utcnow()
    # Housekeeping instead of a scheduled job. Revoked rows stay until they expire: reuse detection needs them.
    db.execute(
        delete(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.expires_at <= now),
    )
    db.add(
        RefreshToken(
            token_hash=_digest(token),
            user_id=user_id,
            family_id=family_id or uuid.uuid4(),
            expires_at=now + lifetime,
            user_agent=(user_agent or "")[:USER_AGENT_MAX_LENGTH] or None,
        )
    )
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=int(lifetime.total_seconds()),
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=cookie_secure(),
    )


def clear_refresh_cookie(response: Response) -> None:
    """Max-Age=0 with the same attributes, so the browser drops the cookie."""
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True, samesite="strict", secure=cookie_secure()
    )


def find_refresh_token(db: Session, token: str | None) -> RefreshToken | None:
    if not token:
        return None
    return db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _digest(token)))


def revoke_family(db: Session, family_id: uuid.UUID) -> None:
    """Revoke every live token of one login (all its rotations). Caller commits."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow()),
    )


def claim_refresh_token(db: Session, row: RefreshToken) -> bool:
    """Revoke one token if it is still live. False when another request revoked it first: the UPDATE is
    conditional, so two parallel /refresh calls with the same token cannot both get a new one."""
    result = db.execute(
        update(RefreshToken)
        .where(RefreshToken.token_id == row.token_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow()),
    )
    return result.rowcount == 1


def revoke_user_sessions(db: Session, user_id: uuid.UUID) -> None:
    """Revoke every refresh token of the user (password change). Caller commits."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow()),
    )


# --- route protection --------------------------------------------------------------------------------

_bearer = HTTPBearer(auto_error=False)  # we answer 401 ourselves (FastAPI versions differ: 401 vs 403)


def user_for_token(db: Session, token: str) -> User:
    user = db.get(User, decode_access_token(token))
    if user is None or user.is_deleted:
        raise _unauthorized("Пользователь не найден.")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User:
    """401 without a token or with a bad one."""
    if credentials is None:
        raise _unauthorized("Требуется авторизация.")
    return user_for_token(db, credentials.credentials)


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User | None:
    """For endpoints open to guests: None without a token. A token that is sent but invalid or expired is
    still 401, so the client refreshes and retries instead of the action silently counting as a guest's."""
    if credentials is None:
        return None
    return user_for_token(db, credentials.credentials)


def require_role(*roles: str):
    """Dependency that lets through only users with one of the given roles (403 otherwise)."""

    def check(request: Request, user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            log.warning(
                "access denied: user=%s role=%s %s %s", user.user_id, user.role, request.method, request.url.path
            )
            raise HTTPException(status_code=403, detail="Недостаточно прав.")
        return user

    return check


# --- account lockout -----------------------------------------------------------------------------------


def lock_seconds_left(user: User, now: datetime) -> int:
    """Seconds until a locked account opens again; 0 when it is not locked."""
    if user.locked_until is None:
        return 0
    return max(0, math.ceil((user.locked_until - now).total_seconds()))


def locked_error(seconds: int) -> HTTPException:
    minutes = max(1, math.ceil(seconds / 60))
    return HTTPException(
        status_code=423,
        detail=f"Слишком много попыток, попробуйте через {minutes} мин.",
        headers={"Retry-After": str(max(1, seconds))},
    )


# --- rate limit of /api/v1/auth/* -----------------------------------------------------------------------


class RateLimiter:
    """Sliding one-minute window of requests per key (client IP), in the memory of this process.

    TODO: Redis for several instances - each worker/instance counts on its own now.
    """

    window = 60.0

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        return hits

    def hit(self, key: str, limit: int) -> int:
        """Count one request. Returns 0 when it is allowed, otherwise seconds until the next one is."""
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:  # drop idle keys so many addresses cannot grow memory forever
                for idle in [k for k in self._hits if not self._recent(k, now)]:
                    del self._hits[idle]
            hits = self._recent(key, now)
            if len(hits) >= limit:
                return max(1, math.ceil(hits[0] + self.window - now))
            hits.append(now)
            self._hits[key] = hits
            return 0

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


auth_rate_limiter = RateLimiter()
verification_rate_limiter = RateLimiter()  # letters per user
write_rate_limiter = RateLimiter()  # orders, donations and AI chat (SEC-05)


def auth_rate_limit(request: Request) -> None:
    """Router dependency of the auth endpoints: 429 with Retry-After above AUTH_RATE_LIMIT_PER_MINUTE.

    The key is the TCP peer address. X-Forwarded-For is not trusted (anyone can send it); behind a reverse
    proxy configure uvicorn --proxy-headers --forwarded-allow-ips so the peer is the real client."""
    _limit(auth_rate_limiter, request.client.host if request.client else "unknown", auth_rate_limit_per_minute())


def write_rate_limit(request: Request) -> None:
    """Dependency of the anonymous write endpoints (orders, donations, AI chat): 429 above
    WRITE_RATE_LIMIT_PER_MINUTE per client IP and endpoint, so a script cannot flood the shop or the AI bill."""
    ip = request.client.host if request.client else "unknown"
    _limit(write_rate_limiter, f"{ip} {request.url.path}", write_rate_limit_per_minute())


def _limit(limiter: RateLimiter, key: str, limit: int) -> None:
    wait = limiter.hit(key, limit)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов. Попробуйте через минуту.",
            headers={"Retry-After": str(wait)},
        )
