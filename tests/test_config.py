from pathlib import Path

import pytest

from kp_generator.config import Settings, get_settings

_SETTINGS_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "OUTPUT_DIR",
    "LOGS_DIR",
    "FONTS_DIR",
)


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Run settings loading in an empty directory without inherited env values."""
    monkeypatch.chdir(tmp_path)
    for name in _SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_settings_load_without_api_key(isolated_env: Path) -> None:
    settings = Settings(_env_file=None)

    assert settings.openai_api_key is None
    assert settings.openai_model is None
    assert settings.openai_base_url is None
    assert settings.output_dir == Path("output")
    assert settings.logs_dir == Path("logs")
    assert settings.fonts_dir == Path("fonts")


def test_settings_read_values_from_env(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("OUTPUT_DIR", "custom-output")
    monkeypatch.setenv("LOGS_DIR", "custom-logs")
    monkeypatch.setenv("FONTS_DIR", "custom-fonts")

    settings = Settings(_env_file=None)

    assert settings.openai_api_key is not None
    assert settings.openai_api_key.get_secret_value() == "sk-test-secret-key"
    assert settings.openai_model == "test-model"
    assert settings.openai_base_url == "https://example.test/v1"
    assert settings.output_dir == Path("custom-output")
    assert settings.logs_dir == Path("custom-logs")
    assert settings.fonts_dir == Path("custom-fonts")


def test_settings_read_values_from_env_file(isolated_env: Path) -> None:
    env_file = isolated_env / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=sk-from-dotenv\n"
        "OPENAI_MODEL=dotenv-model\n"
        "OPENAI_BASE_URL=https://dotenv.test/v1\n",
        encoding="utf-8",
    )

    settings = Settings()

    assert settings.openai_api_key is not None
    assert settings.openai_api_key.get_secret_value() == "sk-from-dotenv"
    assert settings.openai_model == "dotenv-model"
    assert settings.openai_base_url == "https://dotenv.test/v1"


def test_api_key_is_not_leaked_in_repr_or_str(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-super-secret-do-not-leak"
    monkeypatch.setenv("OPENAI_API_KEY", secret)

    settings = Settings(_env_file=None)

    assert secret not in repr(settings)
    assert secret not in str(settings)
    assert secret not in repr(settings.openai_api_key)
    assert secret not in str(settings.openai_api_key)


def test_get_settings_returns_settings_instance(isolated_env: Path) -> None:
    settings = get_settings()

    assert isinstance(settings, Settings)
    assert settings.openai_api_key is None


@pytest.mark.parametrize("raw", ["", "   ", "\t"])
def test_empty_optional_env_values_become_none(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", raw)
    monkeypatch.setenv("OPENAI_MODEL", raw)
    monkeypatch.setenv("OPENAI_BASE_URL", raw)

    settings = Settings(_env_file=None)

    assert settings.openai_api_key is None
    assert settings.openai_model is None
    assert settings.openai_base_url is None


def test_empty_optional_env_file_values_become_none(isolated_env: Path) -> None:
    env_file = isolated_env / ".env"
    env_file.write_text(
        "OPENAI_API_KEY=\nOPENAI_MODEL=   \nOPENAI_BASE_URL=\n",
        encoding="utf-8",
    )

    settings = Settings()

    assert settings.openai_api_key is None
    assert settings.openai_model is None
    assert settings.openai_base_url is None
