from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL

from app.db.models import OrderStatus
from app.lifecycle import Simulation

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

    # Signs login tokens. There is deliberately no default: anyone who knows the secret
    # can log in as any user. HS256 needs at least 32 bytes.
    jwt_secret: Annotated[SecretStr, Field(min_length=32)]
    jwt_expiry_minutes: Annotated[int, Field(gt=0)] = 60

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

    @field_validator("cors_origins", "mcp_allowed_hosts", mode="before")
    @classmethod
    def split_commas(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
