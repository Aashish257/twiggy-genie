"""Turns a bearer token into a user, for both the REST API and the MCP server."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tokens import InvalidTokenError, read_access_token
from app.db.models import User


@dataclass(frozen=True)
class AuthenticatedUser:
    """The signed-in user, without the password hash, so that nothing can return it."""

    id: uuid.UUID
    email: str


def authenticate(session: Session, token: str, settings: Settings) -> AuthenticatedUser | None:
    """Return the token's user, or None if the token or the user is not valid."""
    try:
        user_id = read_access_token(token, settings)
    except InvalidTokenError:
        return None
    # The token stays valid after an account is deleted, so check on every request.
    user = session.execute(select(User.id, User.email).where(User.id == user_id)).one_or_none()
    return None if user is None else AuthenticatedUser(id=user.id, email=user.email)
