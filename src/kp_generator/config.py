"""Application settings loaded from environment variables and .env."""

from pathlib import Path

from pydantic import SecretStr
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


def get_settings() -> Settings:
    """Load settings from the environment and an optional .env file."""
    return Settings()
