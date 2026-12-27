from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import prepare as module
from app.db.prepare import prepare
from app.db.session import create_db_engine
from tests.conftest import alembic_config, temporary_database
from tests.support import catalog


def run(settings: Settings, sql: str) -> object:
    engine = create_db_engine(settings)
    with engine.begin() as connection:
        result = connection.execute(text(sql))
        value = result.scalar() if result.returns_rows else None
    engine.dispose()
    return value


@pytest.mark.integration
def test_an_empty_database_gets_all_tables_and_a_second_run_changes_nothing() -> None:
    with temporary_database() as settings:
        first = prepare(settings)
        assert first.startswith("The migrations were applied.")
        assert "run app.db.seed" in first
        command.check(alembic_config(settings))  # Fails if the models and tables differ.

        engine = create_db_engine(settings)
        with Session(engine) as session, session.begin():
            session.add(catalog()[0])
        engine.dispose()
        assert prepare(settings) == "The database is up to date."


@pytest.mark.integration
def test_existing_users_survive() -> None:
    with temporary_database() as settings:
        command.upgrade(alembic_config(settings), "3f01230e9775")  # The oldest version.
        run(settings, "INSERT INTO users (email) VALUES ('old@example.com')")

        assert prepare(settings).startswith("The migrations were applied.")
        assert run(settings, "SELECT email FROM users") == "old@example.com"


@pytest.mark.integration
def test_servers_that_start_together_do_not_disturb_each_other() -> None:
    with temporary_database() as settings, ThreadPoolExecutor(4) as pool:
        results = list(pool.map(prepare, [settings] * 4))

    assert sorted(result.split(".")[0] for result in results) == [
        "The database is up to date",
        "The database is up to date",
        "The database is up to date",
        "The migrations were applied",
    ]


@pytest.mark.integration
def test_an_older_app_starts_with_a_newer_database_and_leaves_it_alone() -> None:
    with temporary_database() as settings:
        prepare(settings)
        run(settings, "UPDATE alembic_version SET version_num = 'from_the_future'")

        assert prepare(settings).startswith("The database is newer than this version")
        assert run(settings, "SELECT version_num FROM alembic_version") == "from_the_future"


def test_failure_is_reported_without_connection_details(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(
        _env_file=None,
        postgres_host="127.0.0.1",
        postgres_port=1,  # Nothing listens here.
        postgres_user="private-user",
        postgres_password="private-password",
    )
    with pytest.raises(OperationalError):
        prepare(settings, wait_seconds=0)

    monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(module, "prepare", lambda settings: prepare(settings, wait_seconds=0))
    assert module.main() == 1
    error = capsys.readouterr().err
    assert "The server did not answer." in error
    assert "private" not in error


@pytest.mark.integration
def test_a_wrong_password_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings().model_copy(update={"postgres_password": SecretStr("private-password")})
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(module, "prepare", lambda settings: prepare(settings, wait_seconds=0))

    assert module.main() == 1
    error = capsys.readouterr().err
    assert "The user name or the password is wrong." in error
    assert "private" not in error
