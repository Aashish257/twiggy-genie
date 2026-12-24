from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.orm import Session

from app.api.routes import auth
from app.core.config import Settings
from app.core.passwords import HashingBusyError
from app.core.tokens import read_access_token
from app.db.models import User

pytestmark = pytest.mark.integration

EMAIL = "alice@example.com"
PASSWORD = "correct-password"


def login(client: TestClient, email: str = EMAIL, password: str = PASSWORD) -> Response:
    return client.post("/api/auth/login", json={"email": email, "password": password})


@pytest.fixture
def alice(api: TestClient, migrated_settings: Settings) -> str:
    """Sign Alice up, and return her user ID."""
    response = api.post("/api/auth/signup", json={"email": EMAIL, "password": PASSWORD})
    return str(read_access_token(response.json()["access_token"], migrated_settings))


@pytest.fixture
def wrong_password(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Make every password check fail instantly, for tests that need many attempts."""
    verify = Mock(return_value=False)
    monkeypatch.setattr(auth, "verify_password", verify)
    return verify


@pytest.mark.parametrize("email", [EMAIL, " ALICE@Example.com "])
def test_login_returns_a_token_for_the_user(
    api: TestClient, alice: str, migrated_settings: Settings, email: str
) -> None:
    response = login(api, email)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert str(read_access_token(body["access_token"], migrated_settings)) == alice


def test_failed_logins_look_the_same_whatever_the_cause(
    api: TestClient, alice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(api.app.state.db_engine) as session:
        session.add(User(email="no-password@example.com"))
        session.commit()
    verify = Mock(wraps=auth.verify_password)
    monkeypatch.setattr(auth, "verify_password", verify)

    responses = [
        login(api, password="wrong-password"),
        login(api, email="unknown@example.com"),
        login(api, email="no-password@example.com"),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.json() == {"detail": "Incorrect email or password"}
        assert response.headers == responses[0].headers
    # Each did the same slow work, so response times do not reveal the cause either.
    assert verify.call_count == 3


@pytest.mark.parametrize("email", [EMAIL, "unknown@example.com"])
def test_repeated_failures_are_blocked_for_that_email(
    api: TestClient, alice: str, email: str
) -> None:
    for _ in range(auth.FAILED_LOGINS_PER_IP_AND_EMAIL):
        assert login(api, email, "wrong-password").status_code == 401

    # Even the correct password is refused, or guessing could continue.
    response = login(api, email)
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert login(api, "someone-else@example.com").status_code == 401


def test_successful_logins_are_not_limited(api: TestClient, alice: str) -> None:
    for _ in range(auth.FAILED_LOGINS_PER_IP_AND_EMAIL + 1):
        assert login(api).status_code == 200


def test_one_address_cannot_try_many_emails(api: TestClient, wrong_password: Mock) -> None:
    for number in range(auth.FAILED_LOGINS_PER_IP):
        assert login(api, f"user{number}@example.com").status_code == 401

    assert login(api, "another@example.com").status_code == 429


def test_many_addresses_cannot_try_one_email(api: TestClient, wrong_password: Mock) -> None:
    def login_from(number: int) -> int:
        return login(TestClient(api.app, client=(f"203.0.113.{number}", 50000))).status_code

    for number in range(auth.FAILED_LOGINS_PER_EMAIL):
        assert login_from(number) == 401

    assert login_from(200) == 429


def test_parallel_guesses_cannot_pass_the_limit(api: TestClient, wrong_password: Mock) -> None:
    with ThreadPoolExecutor(20) as pool:
        statuses = list(pool.map(lambda _: login(api).status_code, range(20)))

    assert statuses.count(401) == wrong_password.call_count == auth.FAILED_LOGINS_PER_IP_AND_EMAIL
    assert statuses.count(429) == 20 - auth.FAILED_LOGINS_PER_IP_AND_EMAIL


def test_a_busy_server_does_not_use_up_attempts(
    api: TestClient, alice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as busy:
        busy.setattr(auth, "verify_password", Mock(side_effect=HashingBusyError))
        for _ in range(auth.FAILED_LOGINS_PER_IP_AND_EMAIL + 1):
            assert login(api).status_code == 503

    assert login(api).status_code == 200
