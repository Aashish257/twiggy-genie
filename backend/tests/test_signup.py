import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes import auth
from app.core.config import Settings
from app.core.passwords import hash_password, verify_password
from app.core.tokens import read_access_token
from app.db.models import User

pytestmark = pytest.mark.integration

URL = "/api/auth/signup"
EMAIL = "alice@example.com"
PASSWORD = "correct-password"


def saved_users(api: TestClient) -> list[User]:
    with Session(api.app.state.db_engine) as session:
        return list(session.scalars(select(User)))


def test_signup_creates_a_user_and_returns_a_token(
    api: TestClient, migrated_settings: Settings
) -> None:
    response = api.post(URL, json={"email": " Alice@Example.com ", "password": PASSWORD})

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert (body["token_type"], body["expires_in"]) == ("bearer", 3600)

    [user] = saved_users(api)
    assert read_access_token(body["access_token"], migrated_settings) == user.id
    assert user.email == EMAIL
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(SecretStr(PASSWORD), user.password_hash)


def test_second_signup_is_refused_and_changes_nothing(api: TestClient) -> None:
    api.post(URL, json={"email": EMAIL, "password": PASSWORD})
    [before] = saved_users(api)

    response = api.post(URL, json={"email": EMAIL.upper(), "password": "another-password"})

    assert response.status_code == 409
    assert response.json() == {"detail": "An account with this email already exists"}
    [after] = saved_users(api)
    assert (after.id, after.password_hash) == (before.id, before.password_hash)


def test_invalid_signup_creates_nothing(api: TestClient) -> None:
    assert api.post(URL, json={"email": EMAIL, "password": "short"}).status_code == 422
    assert saved_users(api) == []


def test_simultaneous_signups_create_one_account(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests = 8
    password_hash = hash_password(SecretStr(PASSWORD))
    all_hashed = threading.Barrier(requests)

    def hash_together(_: SecretStr) -> str:
        # Holds every request here, so that they all reach the database together.
        all_hashed.wait(timeout=10)
        return password_hash

    monkeypatch.setattr(auth, "hash_password", hash_together)

    with ThreadPoolExecutor(requests) as pool:
        body = {"email": EMAIL, "password": PASSWORD}
        futures = [pool.submit(api.post, URL, json=body) for _ in range(requests)]
        statuses = sorted(future.result().status_code for future in futures)

    assert statuses == [201] + [409] * (requests - 1)
    assert len(saved_users(api)) == 1

def test_too_many_signups_from_one_address_are_refused(api: TestClient) -> None:
    body = {"email": EMAIL, "password": PASSWORD}
    statuses = [api.post(URL, json=body).status_code for _ in range(auth.SIGNUPS_PER_IP)]

    response = api.post(URL, json={"email": "new@example.com", "password": PASSWORD})

    assert 429 not in statuses
    assert response.status_code == 429
    assert 0 < int(response.headers["Retry-After"]) <= 15 * 60
    assert [user.email for user in saved_users(api)] == [EMAIL]
