"""Application settings loaded from environment variables and .env."""

from pathlib import Path
from typing import Any

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the proposal generator."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    openai_base_url: str | None = None
    output_dir: Path = Path("output")
    logs_dir: Path = Path("logs")
    fonts_dir: Path = Path("fonts")

    @field_validator("openai_api_key", "openai_model", "openai_base_url", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: Any) -> Any:
        """Treat empty or whitespace-only environment values as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


def get_settings() -> Settings:
    """Load settings from the environment and an optional .env file."""
    return Settings()
