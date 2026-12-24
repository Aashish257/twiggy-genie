from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings

CONNECT_TIMEOUT_SECONDS = 3


def create_db_engine(settings: Settings) -> Engine:
    """Create an engine. No connection is opened until it is first used."""
    return create_engine(
        settings.database_url,
        # Replaces connections that went stale, for example after a database restart.
        pool_pre_ping=True,
        # Keeps query values, which may be personal data, out of logs and errors.
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )


def get_session(request: Request) -> Iterator[Session]:
    """Provide one session per request. Uncommitted work is rolled back on close."""
    with Session(request.app.state.db_engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
