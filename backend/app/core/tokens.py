"""Signed access tokens (JWTs) that identify a logged-in user."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings

ALGORITHM = "HS256"


class InvalidTokenError(Exception):
    """The token is malformed, tampered with, expired or missing a required claim."""


def create_access_token(user_id: uuid.UUID, settings: Settings) -> str:
    """Return a signed token for the user.

    Anyone holding the token can read its contents, so it carries only the user ID.
    """
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expiry_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def read_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Return the user ID from a valid token, or raise InvalidTokenError.

    This proves only that we issued the token. The caller must still check that the user
    exists.
    """
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            # Never taken from the token, whose header an attacker controls.
            algorithms=[ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
        return uuid.UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        # One error for every cause, so callers cannot reveal why a token failed.
        raise InvalidTokenError("Invalid or expired token") from None