"""Runtime configuration of the backend, read from environment variables.

The backend does not load a .env file itself: docker compose passes variables to the container
and for a local run you export them in the shell (see .env.example).
"""
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

APP_VERSION = "1.1.0"
SERVICE_NAME = "online-church-backend"

# Used when DATABASE_URL is not set (a local run without docker): a throw-away SQLite file.
DEFAULT_SQLITE_PATH = Path(__file__).resolve().parents[1] / "church_dev.db"


def database_url() -> tuple[str, str]:
    """Return (url, source) where source says whether the value came from the environment or the default."""
    value = os.getenv("DATABASE_URL", "").strip()
    if value:
        return value, "env DATABASE_URL"
    return f"sqlite:///{DEFAULT_SQLITE_PATH}", "default (local SQLite file, DATABASE_URL is not set)"


DEFAULT_CORS_ORIGINS = ["http://localhost:3000"]


def cors_origins() -> tuple[list[str], str]:
    """Allowed browser origins: CORS_ORIGINS="http://a,http://b", the local frontend by default.

    The auth endpoints use a cookie, so CORS runs with credentials, and browsers refuse credentials
    with "*": a wildcard is rejected here (the backend does not start) instead of silently breaking login.
    """
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS), "default"
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    if "*" in origins:
        raise RuntimeError(
            'CORS_ORIGINS="*" cannot be used: login sends a cookie and browsers forbid "*" with credentials. '
            "List the frontend addresses instead, e.g. CORS_ORIGINS=http://localhost:3000"
        )
    return origins or list(DEFAULT_CORS_ORIGINS), "env CORS_ORIGINS"


CHAT_PROVIDERS = {"openrouter": "OPENROUTER_API_KEY", "hive": "HIVE_API_KEY"}  # provider -> env var with its key


def chat_provider() -> str:
    """CHAT_PROVIDER: 'openrouter' (default) or 'hive'. An unknown value falls back to the default."""
    value = os.getenv("CHAT_PROVIDER", "").strip().lower()
    return value if value in CHAT_PROVIDERS else "openrouter"


def chat_mode() -> str:
    """'ai' when the key of the selected chat provider is configured, 'demo' otherwise."""
    return "ai" if os.getenv(CHAT_PROVIDERS[chat_provider()], "").strip() else "demo"


def seed_on_startup() -> bool:
    """SEED_ON_STARTUP (default true): fill an empty `items` table with the demo catalogue; outside production
    also create the demo accounts and slots (demo.py)."""
    return os.getenv("SEED_ON_STARTUP", "true").strip().lower() not in {"0", "false", "no", "off"}


def environment() -> str:
    """ENVIRONMENT: 'development' (default) or 'production'. Production refuses unsafe defaults."""
    return os.getenv("ENVIRONMENT", "development").strip().lower() or "development"


def is_production() -> bool:
    return environment() == "production"


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


def _int_setting(name: str, default: int, low: int, high: int) -> int:
    """An integer env variable clamped to [low, high]; a missing or broken value gives the default."""
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return min(max(value, low), high)


JWT_SECRET_MIN_LENGTH = 32
JWT_ALGORITHMS = ("HS256", "HS384", "HS512")  # one shared secret signs and checks: only HMAC algorithms fit

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _development_secret() -> str:
    log.warning(
        "JWT_SECRET is not set: using a random secret for this process (development only). "
        "Tokens stop working after a restart; set JWT_SECRET in .env to keep them."
    )
    return secrets.token_urlsafe(48)


def jwt_secret() -> str:
    """JWT_SECRET signs the access tokens. There is deliberately no fixed default: the repository is public,
    so a known secret would let anyone forge a token for any account.

    Too short -> error. Missing -> error in production; a random per-process secret in development."""
    value = os.getenv("JWT_SECRET", "").strip()
    if not value and not is_production():
        return _development_secret()
    if len(value) < JWT_SECRET_MIN_LENGTH:
        raise RuntimeError(
            f"JWT_SECRET is not set or shorter than {JWT_SECRET_MIN_LENGTH} characters. "
            'Generate one: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return value


def jwt_algorithm() -> str:
    """JWT_ALGORITHM: HS256 (default), HS384 or HS512. Anything else stops the service."""
    value = os.getenv("JWT_ALGORITHM", "HS256").strip().upper() or "HS256"
    if value not in JWT_ALGORITHMS:
        raise RuntimeError(f"JWT_ALGORITHM must be one of {', '.join(JWT_ALGORITHMS)}, got {value!r}")
    return value


def access_token_minutes() -> int:
    """ACCESS_TOKEN_MINUTES: lifetime of an access token, 15 by default (1..1440)."""
    return _int_setting("ACCESS_TOKEN_MINUTES", 15, 1, 24 * 60)


def refresh_token_days() -> int:
    """REFRESH_TOKEN_DAYS: lifetime of a refresh token (the HttpOnly cookie), 7 by default (1..365)."""
    return _int_setting("REFRESH_TOKEN_DAYS", 7, 1, 365)


def login_max_attempts() -> int:
    """LOGIN_MAX_ATTEMPTS: failed logins in a row before the account is locked, 5 by default (1..100)."""
    return _int_setting("LOGIN_MAX_ATTEMPTS", 5, 1, 100)


def login_lock_minutes() -> int:
    """LOGIN_LOCK_MINUTES: how long a locked account stays locked, 15 by default (1..1440)."""
    return _int_setting("LOGIN_LOCK_MINUTES", 15, 1, 24 * 60)


def auth_rate_limit_per_minute() -> int:
    """AUTH_RATE_LIMIT_PER_MINUTE: requests to /api/v1/auth/* per client IP per minute, 20 by default."""
    return _int_setting("AUTH_RATE_LIMIT_PER_MINUTE", 20, 1, 10_000)


def write_rate_limit_per_minute() -> int:
    """WRITE_RATE_LIMIT_PER_MINUTE: orders, donations and AI chat messages per client IP per minute, each counted
    on its own, 30 by default."""
    return _int_setting("WRITE_RATE_LIMIT_PER_MINUTE", 30, 1, 10_000)


PASSWORD_MAX_LENGTH = 128


def password_min_length() -> int:
    """PASSWORD_MIN_LENGTH: 10 by default (8..128)."""
    return _int_setting("PASSWORD_MIN_LENGTH", 10, 8, PASSWORD_MAX_LENGTH)


def cookie_secure() -> bool:
    """COOKIE_SECURE: send the refresh cookie over HTTPS only. Default: false in development (plain
    http://localhost works in every browser), true in production."""
    return _flag("COOKIE_SECURE", is_production())


def frontend_url() -> str:
    """FRONTEND_URL: the address of the site in the links of emails, http://localhost:3000 by default."""
    return os.getenv("FRONTEND_URL", "").strip().rstrip("/") or "http://localhost:3000"


def smtp_host() -> str:
    """SMTP_HOST: the mail server. Empty = no letters; in development the link goes to the log instead."""
    return os.getenv("SMTP_HOST", "").strip()


def smtp_port() -> int:
    """SMTP_PORT: 587 by default (STARTTLS); 465 means TLS from the first byte."""
    return _int_setting("SMTP_PORT", 587, 1, 65535)
