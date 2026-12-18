import pytest

from analytics.src.api.main import app
from analytics.src.security import require_admin


@pytest.fixture(autouse=True)
def _signed_in_as_admin():
    """The report tests check the numbers; access control has its own module (test_access.py)."""
    app.dependency_overrides[require_admin] = lambda: None
    yield
    app.dependency_overrides.pop(require_admin, None)
