import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

ALLOWED_ORIGIN = "http://frontend.test"


@pytest.fixture
def client() -> TestClient:
    # _env_file=None keeps a developer's local .env from affecting tests.
    settings = Settings(_env_file=None, cors_origins=[ALLOWED_ORIGIN])
    return TestClient(create_app(settings))
