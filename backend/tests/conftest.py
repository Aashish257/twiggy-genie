import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, text
from sqlalchemy.orm import Session

# Set before importing app.main, which builds the app and needs a signing secret.
# Environment variables win over .env, so tests never use the real secret.
os.environ["JWT_SECRET"] = "test-only-secret-at-least-32-bytes"
# No test may use a real model, even if .env has one.
os.environ["LLM_PROVIDERS"] = "mock"

from app.core.config import Settings
from app.db.models import Cart, Dish, Restaurant, User
from app.db.session import create_db_engine
from app.main import create_app
from tests.support import catalog

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

ALLOWED_ORIGIN = "http://frontend.test"


@pytest.fixture
def client() -> TestClient:
    # _env_file=None keeps a developer's local .env from affecting tests.
    settings = Settings(_env_file=None, cors_origins=[ALLOWED_ORIGIN])
    return TestClient(create_app(settings))


@contextmanager
def temporary_database() -> Iterator[Settings]:
    """Create an empty database on the configured server and drop it afterwards.

    Tests that write data use this, so they never touch the configured database.
    """
    configured = Settings()
    name = f"twiggy_test_{uuid.uuid4().hex}"
    server = create_db_engine(configured).execution_options(isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
        try:
            yield configured.model_copy(
                # Orders move on only in tests that ask for it.
                update={"postgres_db": name, "order_simulator_enabled": False}
            )
        finally:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    server.dispose()


def alembic_config(settings: Settings) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    config.attributes["settings"] = settings
    return config


@pytest.fixture(scope="session")
def migrated_settings() -> Iterator[Settings]:
    with temporary_database() as settings:
        command.upgrade(alembic_config(settings), "head")
        yield settings


@pytest.fixture
def session(migrated_settings: Settings) -> Iterator[Session]:
    """A session whose work, including commits, is rolled back after the test."""
    engine = create_db_engine(migrated_settings)
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()
    engine.dispose()


def delete_orders(session: Session) -> None:
    """Triggers stop DELETE from removing the items of an order, but not TRUNCATE."""
    session.execute(text("TRUNCATE order_items, orders, order_confirmations"))


@pytest.fixture
def api(migrated_settings: Settings) -> Iterator[TestClient]:
    """A client for the whole API, using a temporary database. Users are deleted afterwards."""
    app = create_app(migrated_settings)
    with TestClient(app) as client:
        yield client
        with Session(app.state.db_engine) as session:
            delete_orders(session)
            session.execute(delete(User))
            session.commit()


@pytest.fixture
def saved_catalog(api: TestClient) -> Iterator[None]:
    """Save the catalog in tests/support.py, and delete it afterwards."""
    with Session(api.app.state.db_engine) as session:
        items = catalog()
        session.add_all(item for item in items if isinstance(item, Restaurant))
        session.flush()
        session.add_all(item for item in items if isinstance(item, Dish))
        session.commit()
    yield
    with Session(api.app.state.db_engine) as session:
        delete_orders(session)
        for model in (Cart, Dish, Restaurant):
            session.execute(delete(model))
        session.commit()
