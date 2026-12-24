import os

import pytest

# Production refuses to start without a signing secret; tests use a fixed, test-only one.
os.environ.setdefault("JWT_SECRET", "test-only-secret-not-for-production-0123456789")


@pytest.fixture(autouse=True)
def _fresh_auth_rate_limit():
    """Every TestClient comes from the same address: without this the per-IP limit of /auth/* would
    carry over from one test to the next."""
    from backend.app.core.security import auth_rate_limiter, verification_rate_limiter, write_rate_limiter

    auth_rate_limiter.clear()
    verification_rate_limiter.clear()
    write_rate_limiter.clear()
    yield
