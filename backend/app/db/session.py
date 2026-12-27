import logging
from collections.abc import Iterator
from typing import Annotated

import psycopg
from fastapi import Depends, Request
from sqlalchemy import Engine, ExceptionContext, create_engine, event
from sqlalchemy.orm import Session

from app.core.config import Settings

CONNECT_TIMEOUT_SECONDS = 3


def _is_not_debug(record: logging.LogRecord) -> bool:
    return record.levelno > logging.DEBUG


# At DEBUG level, SQLAlchemy logs every row it reads, including password hashes.
logging.getLogger("sqlalchemy.engine.Engine").addFilter(_is_not_debug)


def create_db_engine(settings: Settings) -> Engine:
    """Create an engine. No connection is opened until it is first used."""
    engine = create_engine(
        settings.database_url,
        # Replaces connections that went stale, for example after a database restart.
        pool_pre_ping=True,
        # Keeps query values, which may be personal data, out of logs and errors.
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, **settings.database_tls},
    )
    event.listen(engine, "handle_error", _remove_row_values)
    return engine


def _remove_row_values(context: ExceptionContext) -> None:
    """Cut a database error down to its main message.

    PostgreSQL adds a DETAIL line that quotes the rejected row, which can include a
    password hash or an email address. hide_parameters does not cover it.
    """
    error = context.original_exception
    if not isinstance(error, psycopg.Error) or error.diag.message_primary is None:
        return
    full_message = str(error)
    error.args = (error.diag.message_primary,)
    if context.sqlalchemy_exception is not None:
        # SQLAlchemy has already copied the full message into its own error.
        context.sqlalchemy_exception.args = tuple(
            arg.replace(full_message, error.diag.message_primary)
            for arg in context.sqlalchemy_exception.args
        )


def get_session(request: Request) -> Iterator[Session]:
    """Provide one session per request. Uncommitted work is rolled back on close."""
    with Session(request.app.state.db_engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
