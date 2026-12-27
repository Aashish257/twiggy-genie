"""Bring the database up to date before the server starts.

Usage, from backend/: .venv/bin/python -m app.db.prepare

Applies the migrations that are missing, and never removes anything. Safe to run at every
start and from several servers at once: one works, the others wait and find nothing to do.
"""

import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, func, select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.core.config import Settings, get_settings
from app.db.models import Restaurant
from app.db.session import create_db_engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
# Any fixed number. Only servers of this app use it.
LOCK_ID = 7_201_441
WAIT_SECONDS = 60
# Parts of messages from the database driver, and what to do. The messages themselves can
# contain connection details, so they are never shown.
_CAUSES = {
    "password authentication failed": "The user name or the password is wrong.",
    "certificate": "The certificate of the server could not be verified.",
    "resolve host": "The host name does not exist.",
    "timeout": "The server did not answer.",
    "refused": "The server did not answer.",
}


def _connect(engine: Engine, wait_seconds: float) -> Connection:
    """Connect, and wait for a database that is still starting or waking up."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return engine.connect()
        except OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


def prepare(settings: Settings, wait_seconds: float = WAIT_SECONDS) -> str:
    """Apply missing migrations, and return what was done."""
    config = Config(ALEMBIC_INI)
    config.attributes["settings"] = settings
    script = ScriptDirectory.from_config(config)
    engine = create_db_engine(settings)
    try:
        # The lock ends with this transaction. Alembic uses a connection of its own.
        with _connect(engine, wait_seconds) as connection, connection.begin():
            connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
            current = set(MigrationContext.configure(connection).get_current_heads())
            known = {revision.revision for revision in script.walk_revisions()}
            if current - known:
                # After a rollback of the app. Going back would delete data, so it never does.
                return "The database is newer than this version of the app. Nothing was changed."
            if current == set(script.get_heads()):
                result = "The database is up to date."
            else:
                command.upgrade(config, "head")
                result = "The migrations were applied."
        with engine.connect() as connection:
            if not connection.scalar(select(func.count()).select_from(Restaurant)):
                result += " It has no restaurants yet: run app.db.seed."
        return result
    finally:
        engine.dispose()


def main() -> int:
    try:
        print(prepare(get_settings()), flush=True)
    except SQLAlchemyError as error:
        message = str(getattr(error, "orig", None))
        cause = next((_CAUSES[part] for part in _CAUSES if part in message), "")
        print(
            f"The database could not be prepared: {type(error).__name__}. {cause} "
            "Check the POSTGRES_ variables.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
