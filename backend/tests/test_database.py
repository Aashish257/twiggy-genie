import logging
import socket
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.db.session import SessionDep
from app.main import create_app

PASSWORD = "p@ss/w:rd%-sentinel"
USER = "sentinel_user"


@pytest.fixture
def unavailable_settings() -> Iterator[Settings]:
    # A bound socket that is not listening refuses connections and keeps the port reserved.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        yield Settings(
            _env_file=None,
            postgres_user=USER,
            postgres_password=PASSWORD,
            postgres_host="127.0.0.1",
            postgres_port=reserved.getsockname()[1],
        )


def test_unavailable_database_returns_503_without_details(
    unavailable_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level(logging.DEBUG),
        TestClient(create_app(unavailable_settings)) as client,
    ):
        response = client.get("/api/health/db")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    assert "Database health check failed" in caplog.text
    for secret in (PASSWORD, USER, str(unavailable_settings.postgres_port)):
        assert secret not in caplog.text


def test_api_health_does_not_need_the_database(unavailable_settings: Settings) -> None:
    with TestClient(create_app(unavailable_settings)) as client:
        assert client.get("/api/health").status_code == 200


def test_database_url_escapes_and_hides_the_password() -> None:
    settings = Settings(_env_file=None, postgres_password=PASSWORD)

    assert settings.database_url.password == PASSWORD
    assert settings.database_url.drivername == "postgresql+psycopg"
    assert PASSWORD not in repr(settings)
    assert PASSWORD not in str(settings.database_url)


@pytest.mark.integration
def test_available_database_returns_ok() -> None:
    with TestClient(create_app(Settings())) as client:
        response = client.get("/api/health/db")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.integration
def test_request_sessions_release_their_connections() -> None:
    app = create_app(Settings())

    @app.get("/session-test")
    def use_session(session: SessionDep) -> int:
        return session.scalars(text("SELECT 1")).one()

    with TestClient(app) as client:
        for _ in range(20):  # More than the pool can hold, so a leak would fail.
            assert client.get("/session-test").json() == 1
        assert app.state.db_engine.pool.checkedout() == 0
