import os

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


@pytest.fixture
def llm_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in list(os.environ):
        if name.startswith(("LLM_", "GROQ_", "GEMINI_", "CLOUDFLARE_")):
            monkeypatch.delenv(name)
    return monkeypatch


def test_the_offline_model_is_the_default(llm_env: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).llm_providers == ["mock"]


def test_llm_providers_keep_their_order(llm_env: pytest.MonkeyPatch) -> None:
    llm_env.setenv("LLM_PROVIDERS", "gemini, groq")
    llm_env.setenv("GEMINI_API_KEY", "gemini-secret")
    llm_env.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    llm_env.setenv("GROQ_API_KEY", "groq-secret")
    llm_env.setenv("GROQ_MODEL", "openai/gpt-oss-20b")

    settings = Settings(_env_file=None)

    assert settings.llm_providers == ["gemini", "groq"]
    assert "secret" not in repr(settings.gemini_api_key) + repr(settings.groq_api_key)


@pytest.mark.parametrize(
    ("variables", "message"),
    [
        ({"LLM_PROVIDERS": ""}, "at least one provider"),
        ({"LLM_PROVIDERS": "mock,mock"}, "only once"),
        ({"LLM_PROVIDERS": "openai"}, "llm_providers"),
        ({"LLM_PROVIDERS": "groq"}, "set GROQ_API_KEY"),
        ({"LLM_PROVIDERS": "groq", "GROQ_API_KEY": "private"}, "GROQ_MODEL must be one of"),
        (
            {
                "LLM_PROVIDERS": "gemini",
                "GEMINI_API_KEY": "private",
                "GEMINI_MODEL": "gemini-4-neon",  # A real model, but not free.
            },
            "GEMINI_MODEL must be one of",
        ),
        (
            {"LLM_PROVIDERS": "cloudflare", "CLOUDFLARE_API_TOKEN": "private"},
            "set CLOUDFLARE_ACCOUNT_ID",
        ),
        ({"CLOUDFLARE_ACCOUNT_ID": "../../elsewhere"}, "cloudflare_account_id"),
        ({"LLM_TIMEOUT_SECONDS": "0"}, "llm_timeout_seconds"),
    ],
)
def test_wrong_llm_settings_stop_startup(
    llm_env: pytest.MonkeyPatch, variables: dict[str, str], message: str
) -> None:
    for name, value in variables.items():
        llm_env.setenv(name, value)

    with pytest.raises(ValidationError, match=message) as error:
        Settings(_env_file=None)

    assert "private" not in str(error.value)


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


def test_certificates_are_checked_only_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_SSLMODE", raising=False)
    assert Settings(_env_file=None).database_tls == {"sslmode": "prefer"}

    monkeypatch.setenv("POSTGRES_SSLMODE", "verify-full")
    assert Settings(_env_file=None).database_tls == {
        "sslmode": "verify-full",
        "sslrootcert": "system",
    }

    monkeypatch.setenv("POSTGRES_SSLMODE", "verify-ful")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
