import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest

from app.core.config import Settings
from app.core.tokens import InvalidTokenError, create_access_token, read_access_token

SECRET = "a" * 64
ALICE = uuid.UUID("00000000-0000-0000-0000-00000000000a")
BOB = uuid.UUID("00000000-0000-0000-0000-00000000000b")


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, jwt_secret=SECRET, jwt_expiry_minutes=60)


def make_token(
    *, secret: str = SECRET, algorithm: str = "HS256", without: str = "", **changes: Any
) -> str:
    """Build a token by hand. With no arguments, it is valid."""
    now = datetime.now(UTC)
    claims = {"sub": str(ALICE), "iat": now, "exp": now + timedelta(minutes=5)} | changes
    claims.pop(without, None)
    return jwt.encode(claims, secret, algorithm=algorithm)


def test_token_identifies_the_user(settings: Settings) -> None:
    assert read_access_token(create_access_token(ALICE, settings), settings) == ALICE


def test_token_expires_after_the_configured_time(settings: Settings) -> None:
    token = create_access_token(ALICE, settings)
    claims = jwt.decode(token, SECRET, algorithms=["HS256"])

    assert claims["exp"] - claims["iat"] == 60 * 60
    assert set(claims) == {"sub", "iat", "exp"}


def test_handmade_token_is_valid(settings: Settings) -> None:
    # Shows that the tokens below are rejected for their one change, not for another reason.
    assert read_access_token(make_token(), settings) == ALICE


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("", id="empty"),
        pytest.param("not-a-token", id="malformed"),
        pytest.param(make_token(secret="b" * 64), id="signed with another secret"),
        pytest.param(make_token(algorithm="HS512"), id="different algorithm"),
        pytest.param(make_token(secret="", algorithm="none"), id="unsigned"),
        pytest.param(make_token(exp=datetime.now(UTC) - timedelta(seconds=1)), id="expired"),
        pytest.param(make_token(without="exp"), id="never expires"),
        pytest.param(make_token(without="iat"), id="no issue time"),
        pytest.param(make_token(without="sub"), id="no user"),
        pytest.param(make_token(sub="admin"), id="user is not a UUID"),
    ],
)
def test_invalid_tokens_are_rejected(settings: Settings, token: str) -> None:
    with pytest.raises(InvalidTokenError):
        read_access_token(token, settings)


def test_changing_the_user_breaks_the_signature(settings: Settings) -> None:
    header, _, signature = create_access_token(ALICE, settings).split(".")
    _, bobs_payload, _ = create_access_token(BOB, settings).split(".")

    with pytest.raises(InvalidTokenError):
        read_access_token(f"{header}.{bobs_payload}.{signature}", settings)