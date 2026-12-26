import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_origins_are_the_local_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    assert Settings(_env_file=None).cors_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_origins_are_read_from_a_comma_separated_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")

    assert Settings(_env_file=None).cors_origins == ["http://a.test", "http://b.test"]


def test_mcp_limits_allow_a_whole_evaluation(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("USER", "IP"):
        monkeypatch.delenv(f"MCP_REQUESTS_PER_MINUTE_PER_{name}", raising=False)
    settings = Settings(_env_file=None)
    # All 40 sample intents at once from one address, with 25 requests each.
    assert settings.mcp_requests_per_minute_per_ip >= 40 * 25
    assert settings.mcp_requests_per_minute_per_user >= 600

    monkeypatch.setenv("MCP_REQUESTS_PER_MINUTE_PER_USER", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_mcp_hosts_are_local_unless_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    local = ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    assert Settings(_env_file=None).mcp_allowed_hosts == local

    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "api.example.com, localhost:*")
    assert Settings(_env_file=None).mcp_allowed_hosts == ["api.example.com", "localhost:*"]


def test_missing_jwt_secret_stops_startup_without_leaking_other_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JWT_SECRET")
    monkeypatch.setenv("POSTGRES_PASSWORD", "database-password")

    with pytest.raises(ValidationError, match="jwt_secret") as error:
        Settings(_env_file=None)

    assert "database-password" not in str(error.value)


def test_short_jwt_secret_is_rejected_without_being_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short-secret")

    with pytest.raises(ValidationError, match="at least 32") as error:
        Settings(_env_file=None)

    assert "too-short-secret" not in str(error.value)


def test_jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_EXPIRY_MINUTES", raising=False)
    settings = Settings(_env_file=None)

    assert settings.jwt_expiry_minutes == 60
    assert settings.jwt_secret.get_secret_value() not in repr(settings)


@pytest.mark.parametrize("minutes", ["0", "-5"])
def test_expiry_must_be_positive(monkeypatch: pytest.MonkeyPatch, minutes: str) -> None:
    monkeypatch.setenv("JWT_EXPIRY_MINUTES", minutes)

    with pytest.raises(ValidationError, match="jwt_expiry_minutes"):
        Settings(_env_file=None)
