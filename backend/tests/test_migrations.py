import pytest
from alembic import command
from sqlalchemy import inspect, text

from app.core.config import Settings
from app.db.models import Base
from app.db.session import create_db_engine
from tests.conftest import alembic_config, temporary_database

pytestmark = pytest.mark.integration


def table_names(settings: Settings) -> set[str]:
    engine = create_db_engine(settings)
    try:
        return set(inspect(engine).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()


def test_upgrade_downgrade_and_upgrade_again() -> None:
    with temporary_database() as settings:
        config = alembic_config(settings)

        command.upgrade(config, "head")
        assert table_names(settings) == set(Base.metadata.tables)
        command.check(config)  # Fails if the models and migrations differ.

        command.downgrade(config, "base")
        assert table_names(settings) == set()

        command.upgrade(config, "head")
        assert table_names(settings) == set(Base.metadata.tables)


def test_adding_password_hash_keeps_existing_users() -> None:
    with temporary_database() as settings:
        config = alembic_config(settings)
        command.upgrade(config, "3f01230e9775")  # The schema before password_hash.

        engine = create_db_engine(settings)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO users (email) VALUES ('old@example.com')"))

        command.upgrade(config, "head")

        with engine.connect() as connection:
            row = connection.execute(text("SELECT email, password_hash FROM users")).one()
        engine.dispose()
        assert row == ("old@example.com", None)
