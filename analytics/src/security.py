"""Access control of the analytics service (SEC-01): admin-only reports and a limit on anonymous telemetry.

The backend issues the access tokens (backend/app/core/security.py); both services share JWT_SECRET.
"""
import logging
import threading
import time
from collections import Counter

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from analytics.src.config import settings

log = logging.getLogger(__name__)

TOKEN_ISSUER = "online-church"
TOKEN_AUDIENCE = "online-church-web"
JWT_SECRET_MIN_LENGTH = 32

_bearer = HTTPBearer(auto_error=False)  # we answer 401 ourselves (FastAPI versions differ: 401 vs 403)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    """401 without a valid access token, 403 for any role but admin, 503 while JWT_SECRET is not configured."""
    if len(settings.JWT_SECRET) < JWT_SECRET_MIN_LENGTH:
        log.error("JWT_SECRET is not set or shorter than %d characters: reports are closed", JWT_SECRET_MIN_LENGTH)
        raise HTTPException(status_code=503, detail="Аналитика временно недоступна: не настроена проверка доступа.")
    if credentials is None:
        raise _unauthorized("Требуется авторизация.")
    try:
        claims = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            audience=TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
    except jwt.PyJWTError:
        raise _unauthorized("Недействительный или просроченный токен.") from None
    # shortcut: a demoted admin keeps access until the token expires (ACCESS_TOKEN_MINUTES), read users.role if that
    # becomes too long.
    if claims.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Недостаточно прав.")


_hits: Counter[str] = Counter()
_hits_minute = 0
_hits_lock = threading.Lock()


def limit_sessions(request: Request) -> None:
    """429 above SESSIONS_RATE_LIMIT_PER_MINUTE writes per client IP in one clock minute.

    The key is the TCP peer: X-Forwarded-For is not trusted, behind a proxy use uvicorn --proxy-headers.
    """
    # shortcut: counted in the memory of this process, move to Redis when several instances run.
    global _hits_minute
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    with _hits_lock:
        if int(now // 60) != _hits_minute:
            _hits_minute = int(now // 60)
            _hits.clear()
        _hits[ip] += 1
        allowed = _hits[ip] <= settings.SESSIONS_RATE_LIMIT_PER_MINUTE
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов. Попробуйте через минуту.",
            headers={"Retry-After": str(60 - int(now % 60))},
        )
