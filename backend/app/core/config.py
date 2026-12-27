from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL

from app.db.models import OrderStatus
from app.lifecycle import Simulation
from app.llm.models import FREE_TIER_MODELS

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# At most a day, which also excludes infinity.
Seconds = Annotated[float, Field(gt=0, le=86_400)]


class Settings(BaseSettings):
    """Settings read from environment variables, then the repository's .env file."""

    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        extra="ignore",
        # Validation errors would otherwise print rejected values, including secrets.
        hide_input_in_errors=True,
    )

    # NoDecode lets CORS_ORIGINS be a comma-separated string instead of JSON.
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # The hostnames at which clients reach /mcp. ":*" allows any port.
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = [
        "localhost",
        "localhost:*",
        "127.0.0.1",
        "127.0.0.1:*",
    ]

    # Limits for /mcp. The one for an address is higher, because many evaluation users, or
    # everyone behind the same proxy, can share an address.
    mcp_requests_per_minute_per_user: Annotated[int, Field(gt=0)] = 600
    mcp_requests_per_minute_per_ip: Annotated[int, Field(gt=0)] = 3000

    postgres_user: str = "twiggy"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "twiggy_genie"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    # "prefer" suits a local database. Over the internet, use "verify-full": it encrypts, and
    # checks the server's certificate against the certificate authorities of this computer.
    postgres_sslmode: Literal["disable", "prefer", "require", "verify-full"] = "prefer"

    # The built website (frontend/dist), to serve it together with the API. Vite does this in
    # development.
    website_dir: Path | None = None

    # Signs login tokens. There is deliberately no default: anyone who knows the secret
    # can log in as any user. HS256 needs at least 32 bytes.
    jwt_secret: Annotated[SecretStr, Field(min_length=32)]
    jwt_expiry_minutes: Annotated[int, Field(gt=0)] = 60

    # Language models, asked in this order until one answers. "mock" works offline.
    llm_providers: Annotated[list[Literal["groq", "gemini", "cloudflare", "mock"]], NoDecode] = [
        "mock"
    ]
    # Each listed provider needs a key and a model. Nothing is chosen by default.
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = ""
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""
    cloudflare_api_token: SecretStr = SecretStr("")
    cloudflare_account_id: Annotated[str, Field(pattern="^([0-9a-f]{32})?$")] = ""
    cloudflare_model: str = ""
    llm_timeout_seconds: Annotated[float, Field(gt=0, le=300)] = 30
    # How long to leave a provider alone after it failed, unless it says how long to wait.
    llm_rest_seconds: Annotated[float, Field(ge=0, le=3600)] = 30
    llm_max_output_tokens: Annotated[int, Field(ge=1, le=32_768)] = 2048

    # Genie. The user's token is sent to this address, so it must be this backend.
    agent_mcp_url: Annotated[str, Field(pattern="^https?://")] = "http://localhost:8000/mcp"
    # Limits for one message from the user.
    agent_max_model_calls: Annotated[int, Field(ge=1, le=20)] = 8
    agent_turn_seconds: Annotated[float, Field(gt=0, le=600)] = 90

    # Moves orders on automatically. Each time is counted from the previous step.
    order_simulator_enabled: bool = True
    order_simulator_interval_seconds: Seconds = 1
    order_accepted_after_seconds: Seconds = 15
    order_preparing_after_seconds: Seconds = 15
    order_out_for_delivery_after_seconds: Seconds = 60
    order_delivered_after_seconds: Seconds = 90

    @property
    def order_simulation(self) -> Simulation:
        return Simulation(
            is_enabled=self.order_simulator_enabled,
            delays={
                OrderStatus.ACCEPTED: timedelta(seconds=self.order_accepted_after_seconds),
                OrderStatus.PREPARING: timedelta(seconds=self.order_preparing_after_seconds),
                OrderStatus.OUT_FOR_DELIVERY: timedelta(
                    seconds=self.order_out_for_delivery_after_seconds
                ),
                OrderStatus.DELIVERED: timedelta(seconds=self.order_delivered_after_seconds),
            },
        )

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def database_tls(self) -> dict[str, str]:
        """Connection arguments for Psycopg."""
        arguments = {"sslmode": self.postgres_sslmode}
        if self.postgres_sslmode == "verify-full":
            arguments["sslrootcert"] = "system"
        return arguments

    def llm_model(self, provider: str) -> str:
        return getattr(self, f"{provider}_model")

    @model_validator(mode="after")
    def check_llm_providers(self) -> Self:
        if len(set(self.llm_providers)) != len(self.llm_providers) or not self.llm_providers:
            raise ValueError("LLM_PROVIDERS must name at least one provider, each only once")
        needed = {
            "groq": {"GROQ_API_KEY": self.groq_api_key},
            "gemini": {"GEMINI_API_KEY": self.gemini_api_key},
            "cloudflare": {
                "CLOUDFLARE_API_TOKEN": self.cloudflare_api_token,
                "CLOUDFLARE_ACCOUNT_ID": self.cloudflare_account_id,
            },
        }
        for provider in self.llm_providers:
            if provider == "mock":
                continue
            missing = [name for name, value in needed[provider].items() if not value]
            if missing:
                raise ValueError(f"LLM_PROVIDERS has {provider}, so set {' and '.join(missing)}")
            allowed = FREE_TIER_MODELS[provider]
            if self.llm_model(provider) not in allowed:
                raise ValueError(f"{provider.upper()}_MODEL must be one of: {', '.join(allowed)}")
        return self

    @field_validator("website_dir")
    @classmethod
    def check_website(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "index.html").is_file():
            raise ValueError("WEBSITE_DIR must contain the built website, with index.html")
        return value

    @field_validator("cors_origins", "mcp_allowed_hosts", "llm_providers", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
