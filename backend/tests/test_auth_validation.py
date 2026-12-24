import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.routes.auth import LoginRequest, SignupRequest
from app.core.config import Settings
from app.main import create_app

EMAIL = "alice@example.com"
PASSWORD = "correct-password"


def test_email_is_trimmed_and_lowercased() -> None:
    assert SignupRequest(email="  Alice@Example.COM ", password=PASSWORD).email == EMAIL
    assert LoginRequest(email="  Alice@Example.COM ", password=PASSWORD).email == EMAIL


@pytest.mark.parametrize("email", ["", "alice", "alice@", "@example.com", "a b@example.com"])
def test_invalid_emails_are_rejected(email: str) -> None:
    with pytest.raises(ValidationError, match="email"):
        SignupRequest(email=email, password=PASSWORD)


@pytest.mark.parametrize("length", [12, 128])
def test_password_length_limits_are_accepted(length: int) -> None:
    SignupRequest(email=EMAIL, password="x" * length)


@pytest.mark.parametrize("length", [0, 11, 129])
def test_passwords_outside_the_limits_are_rejected(length: int) -> None:
    with pytest.raises(ValidationError, match="password"):
        SignupRequest(email=EMAIL, password="x" * length)


def test_login_accepts_a_password_below_the_signup_minimum() -> None:
    LoginRequest(email=EMAIL, password="short")


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('{"email": "alice@example.com", "password": "MY-SECRET"}', id="too short"),
        pytest.param('{"password": "MY-SECRET-PASSWORD"}', id="missing email"),
        pytest.param('{"password": "MY-SECRET-PASSWORD",', id="broken JSON"),
        pytest.param('"MY-SECRET-PASSWORD"', id="not an object"),
        pytest.param(
            '{"email": "alice@example.com", "password": "MY-SECRET-PASSWORD\\ud800"}',
            id="broken Unicode",
        ),
    ],
)
def test_validation_errors_do_not_repeat_the_password(body: str) -> None:
    app = create_app(Settings(_env_file=None))

    @app.post("/signup")
    def signup(request: SignupRequest) -> None: ...

    response = TestClient(app).post(
        "/signup", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert "MY-SECRET" not in response.text
    assert all(set(item) == {"type", "loc", "msg"} for item in response.json()["detail"])
