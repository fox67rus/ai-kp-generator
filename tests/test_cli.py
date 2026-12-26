import logging
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from kp_generator.cli import main
from kp_generator.logger_setup import LOGGER_NAME, close_logging

_FONTS_DIR = Path(__file__).resolve().parents[1] / "fonts"
_SAMPLE_CSV = Path(__file__).resolve().parents[1] / "data" / "sample_clients.csv"
_SETTINGS_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "OUTPUT_DIR",
    "LOGS_DIR",
    "FONTS_DIR",
)


@pytest.fixture(autouse=True)
def _close_kp_logger() -> Iterator[None]:
    yield
    close_logging(logging.getLogger(LOGGER_NAME))


@pytest.fixture
def isolated_cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Run the CLI in a temporary directory without inherited settings or .env."""
    monkeypatch.chdir(tmp_path)
    for name in _SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("FONTS_DIR", str(_FONTS_DIR))
    return tmp_path


def test_main_without_input_exits_with_code_2() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main([])

    assert exc_info.value.code == 2


def test_dry_run_returns_zero_and_prints_summary(
    isolated_cli_env: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_path = isolated_cli_env / "sample_clients.csv"
    shutil.copy(_SAMPLE_CSV, input_path)
    output_dir = isolated_cli_env / "cli-output"

    exit_code = main(
        [
            "--input",
            str(input_path),
            "--output",
            str(output_dir),
            "--dry-run",
        ]
    )
    captured = capsys.readouterr()

    pdfs = list(output_dir.rglob("*.pdf"))
    assert exit_code == 0
    assert "Готово: создано 5 из 5 КП, ошибок: 0, пропущено строк: 0" in captured.out
    assert "generation.log" in captured.out
    assert "history.csv" in captured.out
    assert len(pdfs) == 5
    assert (isolated_cli_env / "logs" / "history.csv").is_file()


def test_missing_input_file_returns_two_with_clear_message(
    isolated_cli_env: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = isolated_cli_env / "missing.csv"

    exit_code = main(["--input", str(missing), "--dry-run"])
    captured = capsys.readouterr()

    log_text = (isolated_cli_env / "logs" / "generation.log").read_text(encoding="utf-8")
    needle = "Файл не найден"

    assert exit_code == 2
    assert captured.err.count(needle) == 1
    assert str(missing) in captured.err
    assert needle in log_text
    assert str(missing) in log_text
    assert not (isolated_cli_env / "output").exists() or not list(
        (isolated_cli_env / "output").rglob("*.pdf")
    )
