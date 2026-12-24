import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.core.config import Settings
from app.core.tokens import create_access_token, read_access_token
from app.db.models import User

pytestmark = pytest.mark.integration

EMAIL = "alice@example.com"


@pytest.fixture
def token(api: TestClient) -> str:
    """Add a protected endpoint to the app, sign Alice up, and return her token."""

    @api.app.get("/whoami")
    def whoami(user: CurrentUser):  # No return type, so FastAPI returns all it is given.
        return user

    body = {"email": EMAIL, "password": "correct-password"}
    return api.post("/api/auth/signup", json=body).json()["access_token"]


def assert_rejected(api: TestClient, authorization: str | None) -> None:
    headers = {} if authorization is None else {"Authorization": authorization.encode("latin-1")}
    response = api.get("/whoami", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_token_identifies_the_user_without_exposing_the_hash(
    api: TestClient, token: str
) -> None:
    response = api.get("/whoami", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert set(response.json()) == {"id", "email"}
    assert response.json()["email"] == EMAIL


@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer ", "Bearer not-a-token", "Bearer \xe9", "Basic YTpi"],
)
def test_missing_or_malformed_tokens_are_rejected(
    api: TestClient, token: str, authorization: str | None
) -> None:
    assert_rejected(api, authorization)


def test_token_sent_with_another_scheme_is_rejected(api: TestClient, token: str) -> None:
    assert_rejected(api, f"Basic {token}")


def test_tampered_token_is_rejected(
    api: TestClient, token: str, migrated_settings: Settings
) -> None:
    header, _, signature = token.split(".")
    other_payload = create_access_token(uuid.uuid4(), migrated_settings).split(".")[1]

    assert_rejected(api, f"Bearer {header}.{other_payload}.{signature}")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"jwt_expiry_minutes": -1}, id="expired"),
        pytest.param({"jwt_secret": SecretStr("x" * 32)}, id="signed with another secret"),
    ],
)
def test_expired_and_forged_tokens_are_rejected(
    api: TestClient, token: str, migrated_settings: Settings, change: dict[str, object]
) -> None:
    alice = read_access_token(token, migrated_settings)
    settings = migrated_settings.model_copy(update=change)

    assert_rejected(api, f"Bearer {create_access_token(alice, settings)}")


def test_deleted_user_is_rejected(api: TestClient, token: str) -> None:
    with Session(api.app.state.db_engine) as session:
        session.execute(delete(User))
        session.commit()

    assert_rejected(api, f"Bearer {token}")
