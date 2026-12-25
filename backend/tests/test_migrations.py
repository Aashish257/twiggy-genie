import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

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


def test_extending_profiles_keeps_existing_data_and_does_not_invent_any() -> None:
    with temporary_database() as settings:
        config = alembic_config(settings)
        command.upgrade(config, "b9ac9d2b7f34")  # The schema before the change.

        engine = create_db_engine(settings)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "WITH new_user AS (INSERT INTO users (email) VALUES ('old@example.com')"
                    " RETURNING id) INSERT INTO profiles (user_id, diet, allergens, budget)"
                    " SELECT id, 'jain', '{peanut}', 250 FROM new_user"
                )
            )

        command.upgrade(config, "head")

        with engine.begin() as connection:
            row = connection.execute(
                text("SELECT diet, allergens, budget, delivery_address, latitude FROM profiles")
            ).one()
            assert row == ("jain", ["peanut"], 250, None, None)
            connection.execute(text("UPDATE profiles SET allergens = NULL"))

        # Going back would have to turn "not stated" into "no allergies", so it must fail.
        with pytest.raises(IntegrityError):
            command.downgrade(config, "b9ac9d2b7f34")
        engine.dispose()


def test_confirm_before_ordering_never_deletes_orders() -> None:
    with temporary_database() as settings:
        config = alembic_config(settings)
        command.upgrade(config, "a83d5f20c6e1")  # The schema before the change.

        engine = create_db_engine(settings)
        with engine.begin() as connection:
            for statement in (
                "INSERT INTO users (email) VALUES ('old@example.com')",
                "INSERT INTO restaurants VALUES"
                " ('R901', 'Name', 'Pune', 'Thai', '', 18, 73, 4, '10:00-23:00', true, 2)",
                "INSERT INTO orders (user_id, restaurant_id, total_amount)"
                " SELECT id, 'R901', 100 FROM users",
            ):
                connection.execute(text(statement))

        with pytest.raises(DBAPIError, match="must be empty to migrate"):
            command.upgrade(config, "head")

        with engine.connect() as connection:
            assert connection.scalar(text("SELECT total_amount FROM orders")) == 100
        engine.dispose()
