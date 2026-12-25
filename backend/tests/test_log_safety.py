"""Passwords, hashes, tokens and personal data must not reach logs or error messages."""

import logging
import traceback
import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.passwords import hash_password, verify_password
from app.core.tokens import InvalidTokenError, create_access_token, read_access_token
from app.db.models import User
from app.db.session import create_db_engine

EMAIL = "private@example.com"


def test_password_and_token_functions_log_nothing(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    settings = Settings(_env_file=None)

    password_hash = hash_password(SecretStr("correct-password"))
    verify_password(SecretStr("wrong-password"), password_hash)
    token = create_access_token(uuid.uuid4(), settings)
    with pytest.raises(InvalidTokenError):
        read_access_token(token + "x", settings)

    assert caplog.records == []


@pytest.mark.integration
def test_rejected_password_is_not_in_the_error(session: Session) -> None:
    session.add(User(email=EMAIL, password_hash="plaintext-password"))

    with pytest.raises(IntegrityError, match="password_hash_is_argon2id") as error:
        session.flush()

    # What a log would contain, including the driver error underneath.
    logged = "".join(traceback.format_exception(error.value))
    assert "plaintext-password" not in logged
    assert EMAIL not in logged


@pytest.mark.integration
def test_duplicate_email_is_not_in_the_error(session: Session) -> None:
    session.add(User(email=EMAIL))
    session.flush()
    session.add(User(email=EMAIL))

    with pytest.raises(IntegrityError, match="uq_users_email_lower") as error:
        session.flush()

    assert EMAIL not in "".join(traceback.format_exception(error.value))


@pytest.mark.integration
def test_sql_logging_hides_values(
    migrated_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    # SQLAlchemy checks the level when the engine is created, so set it first.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")
    engine = create_db_engine(migrated_settings)
    password_hash = hash_password(SecretStr("correct-password"))

    with Session(engine) as session:
        session.add(User(email=EMAIL, password_hash=password_hash))
        session.flush()
        session.expire_all()
        assert session.query(User).one().password_hash == password_hash
    engine.dispose()

    assert "INSERT INTO users" in caplog.text
    assert EMAIL not in caplog.text
    assert password_hash not in caplog.text


@pytest.mark.integration
def test_signup_and_login_log_nothing_sensitive(
    request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> None:
    # Set before the app and its database engine are created, so that everything is logged.
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")
    api = request.getfixturevalue("api")
    body = {"email": EMAIL, "password": "correct-password"}

    signup = api.post("/api/auth/signup", json=body)
    duplicate = api.post("/api/auth/signup", json=body)
    login = api.post("/api/auth/login", json=body)
    failed = api.post("/api/auth/login", json=body | {"password": "wrong-password"})

    statuses = [response.status_code for response in (signup, duplicate, login, failed)]
    assert statuses == [201, 409, 200, 401]
    assert "INSERT INTO users" in caplog.text
    tokens = [signup.json()["access_token"], login.json()["access_token"]]
    for secret in [EMAIL, "correct-password", "wrong-password", "$argon2id$", *tokens]:
        assert secret not in caplog.text


@pytest.mark.integration
def test_profile_updates_log_nothing_sensitive(
    request: pytest.FixtureRequest, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy.engine")
    api = request.getfixturevalue("api")
    account = {"email": EMAIL, "password": "correct-password"}
    token = api.post("/api/auth/signup", json=account).json()["access_token"]
    profile = {
        "delivery_address": "12 Private Road",
        "allergens": ["shellfish"],
        "latitude": 12.98765,
        "longitude": 77.65432,
    }

    response = api.patch(
        "/api/profile", json=profile, headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert "INSERT INTO profiles" in caplog.text
    for private in ["12 Private Road", "shellfish", "12.98765", "77.65432"]:
        assert private not in caplog.text
