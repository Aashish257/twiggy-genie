from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import URL

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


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

    postgres_user: str = "twiggy"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "twiggy_genie"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # Signs login tokens. There is deliberately no default: anyone who knows the secret
    # can log in as any user. HS256 needs at least 32 bytes.
    jwt_secret: Annotated[SecretStr, Field(min_length=32)]
    jwt_expiry_minutes: Annotated[int, Field(gt=0)] = 60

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

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
