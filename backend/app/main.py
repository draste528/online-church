import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .api import (
    appointment_analytics,
    appointments,
    auth,
    chat,
    donations,
    group_chat,
    items,
    orders,
    search,
    users,
)
from .config import (
    APP_VERSION,
    CHAT_PROVIDERS,
    SERVICE_NAME,
    access_token_minutes,
    auth_rate_limit_per_minute,
    chat_mode,
    chat_provider,
    cookie_secure,
    cors_origins,
    database_url,
    environment,
    is_production,
    jwt_algorithm,
    jwt_secret,
    login_lock_minutes,
    login_max_attempts,
    refresh_token_days,
    seed_on_startup,
)
from .db import get_engine, init_db, safe_database_url
from .demo import seed_demo
from .logging_config import REQUEST_ID_HEADER, RequestLoggingMiddleware, configure_logging

LOG_LEVEL = configure_logging()
log = logging.getLogger(__name__)


def log_startup_report() -> None:
    """One block of log lines that answers 'what is this process running with?'."""
    # Production without a proper JWT_SECRET does not start; development falls back to a random secret.
    jwt_secret()
    jwt_algorithm()
    _, db_source = database_url()
    origins, origins_source = cors_origins()
    log.info(
        "Starting %s v%s (environment %s, log level %s)",
        SERVICE_NAME,
        APP_VERSION,
        environment(),
        logging.getLevelName(LOG_LEVEL),
    )
    log.info("Config comes from process environment variables; the backend does not read a .env file itself")
    log.info("Database URL: %s (source: %s)", safe_database_url(), db_source)
    log.info("CORS origins: %s (source: %s)", ",".join(origins), origins_source)
    log.info(
        "Auth: %s access tokens live %d min, refresh cookie %d days (Secure=%s); lock after %d failures "
        "for %d min; %d auth requests per IP per minute",
        jwt_algorithm(),
        access_token_minutes(),
        refresh_token_days(),
        cookie_secure(),
        login_max_attempts(),
        login_lock_minutes(),
        auth_rate_limit_per_minute(),
    )
    if is_production() and not cookie_secure():
        log.warning("COOKIE_SECURE=false in production: the refresh cookie may travel over plain http")
    provider = chat.active_provider()
    key_env = CHAT_PROVIDERS[chat_provider()]
    if chat_mode() == "ai":
        models = ",".join(provider.models())
        log.info("Chat mode: ai (provider %s, %s is set, models %s)", provider.name, key_env, models)
    else:
        log.info("Chat mode: demo (provider %s, %s is not set)", provider.name, key_env)
    available, detail = init_db()
    if available:
        log.info("Database: available")
        if seed_on_startup() and not is_production():
            seed_demo_data()
    else:
        log.error("Database: UNAVAILABLE (%s); donations, shop and orders will answer 503, chat keeps working", detail)


def seed_demo_data() -> None:
    """Demo accounts and slots (backend/app/demo.py); a failure is logged and never stops the start."""
    try:
        accounts, slots = seed_demo(get_engine())
    except SQLAlchemyError as exc:
        log.error("Demo data not loaded: %s", type(exc).__name__)
        return
    log.info("Demo data: %d accounts and %d slots created (password in backend/README.md)", accounts, slots)


@asynccontextmanager
async def lifespan(_: FastAPI):
    log_startup_report()
    yield
    log.info("Shutting down %s", SERVICE_NAME)


PUBLIC_DOCS = not is_production()  # SEC-09: no Swagger and no schema to read in production
app = FastAPI(
    title="Online Orthodox Church API",
    version=APP_VERSION,
    description="Backend API for church shop, prayer requests, and pastoral services.",
    lifespan=lifespan,
    docs_url="/docs" if PUBLIC_DOCS else None,
    redoc_url="/redoc" if PUBLIC_DOCS else None,
    openapi_url="/openapi.json" if PUBLIC_DOCS else None,
)

_origins, _ = cors_origins()  # raises on "*": no start with a CORS setup that cannot carry the login cookie
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    # The refresh token travels in an HttpOnly cookie, so the frontend sends credentials: 'include'.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[REQUEST_ID_HEADER],
)
# Added last = outermost, so preflight requests and error responses are logged and carry the request id too.
app.add_middleware(RequestLoggingMiddleware)


# Readable Russian texts for Pydantic's built-in (English) messages; custom validators already use Russian.
RU_MESSAGES = {
    "missing": "Обязательное поле.",
    "literal_error": "Недопустимое значение.",
    "enum": "Недопустимое значение.",
    "string_type": "Ожидается строка.",
    "string_too_short": "Слишком короткое значение.",
    "string_too_long": "Слишком длинное значение.",
    "string_pattern_mismatch": "Недопустимые символы (разрешены латинские буквы, цифры, «_», «.» и «-»).",
    "extra_forbidden": "Это поле нельзя передавать.",
    "json_invalid": "Некорректный JSON в теле запроса.",
}


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """422 with readable messages and without echoing the submitted values (they may be card data)."""
    errors = []
    for err in exc.errors():
        kind = err.get("type", "")
        msg = RU_MESSAGES.get(kind) or str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        errors.append({"loc": list(err.get("loc", ())), "msg": msg, "type": kind})
    log.info(
        "Validation failed for %s %s: fields=%s",
        request.method,
        getattr(request.scope.get("route"), "path", "unknown"),
        [e["loc"][1:] for e in errors],
    )
    return JSONResponse({"detail": errors}, status_code=422)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request: Request, exc: SQLAlchemyError):
    """Shop and orders need the database: answer 503 (not a bare 500) so the UI can show 'service unavailable'."""
    log.error(
        "Database error on %s %s: %s",
        request.method,
        getattr(request.scope.get("route"), "path", "unknown"),
        type(exc).__name__,
    )
    return JSONResponse({"detail": "База данных временно недоступна. Попробуйте позже."}, status_code=503)


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(items.router)
app.include_router(search.router)
app.include_router(orders.router)
app.include_router(chat.router)
app.include_router(group_chat.router)
app.include_router(donations.router)
app.include_router(appointments.router)
app.include_router(appointment_analytics.router)


@app.get("/health", tags=["System"])
async def health_check():
    """Health check endpoint for container readiness."""
    return {"status": "ok", "service": SERVICE_NAME}
