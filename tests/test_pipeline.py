import csv
import logging
import shutil
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from kp_generator.config import Settings
from kp_generator.logger_setup import LOGGER_NAME, close_logging, setup_logging
from kp_generator.models import ProposalContent, WorkStage
from kp_generator.pdf_builder import PdfBuildError, build_pdf
from kp_generator.pipeline import FatalError, run_pipeline

_FONTS_DIR = Path(__file__).resolve().parents[1] / "fonts"
_SAMPLE_CSV = Path(__file__).resolve().parents[1] / "data" / "sample_clients.csv"
_MSK = timezone(timedelta(hours=3))
_NOW = datetime(2026, 12, 26, 12, 0, 0, tzinfo=_MSK)
_FAKE_API_KEY = "sk-fake-pipeline-test-key"
_FAILING_COMPANY = 'ООО "ТехноСтрой"'


@pytest.fixture(autouse=True)
def _close_kp_logger() -> Iterator[None]:
    yield
    close_logging(logging.getLogger(LOGGER_NAME))


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    data: dict[str, object] = {
        "openai_api_key": None,
        "openai_model": None,
        "openai_base_url": None,
        "output_dir": tmp_path / "output",
        "logs_dir": tmp_path / "logs",
        "fonts_dir": _FONTS_DIR,
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)


def _copy_sample(tmp_path: Path) -> Path:
    destination = tmp_path / "sample_clients.csv"
    shutil.copy(_SAMPLE_CSV, destination)
    return destination


def _logger(settings: Settings) -> logging.Logger:
    return setup_logging(settings.logs_dir, console=False)


def _flush(logger: logging.Logger) -> None:
    for handler in logger.handlers:
        handler.flush()


def _pdf_files(output_dir: Path) -> list[Path]:
    return sorted(path for path in output_dir.rglob("*.pdf") if path.is_file())


def _history_rows(history_path: Path) -> list[list[str]]:
    with history_path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle, delimiter=";"))


def _log_text(logs_dir: Path) -> str:
    return (logs_dir / "generation.log").read_text(encoding="utf-8")


def _proposal() -> ProposalContent:
    return ProposalContent(
        title="Коммерческое предложение",
        greeting="Здравствуйте!",
        problem_summary="Нужна автоматизация обработки заявок.",
        solution="Предлагаем поэтапное внедрение.",
        stages=[
            WorkStage(
                name="Анализ",
                description="Собираем требования.",
                duration="1 неделя",
                price=Decimal("100000"),
            ),
            WorkStage(
                name="Внедрение",
                description="Настраиваем решение.",
                duration="2 недели",
                price=Decimal("150000"),
            ),
            WorkStage(
                name="Запуск",
                description="Передаём результат.",
                duration="1 неделя",
                price=Decimal("50000"),
            ),
        ],
        total_cost=Decimal("300000"),
        benefits=["Понятные сроки"],
        call_to_action="Давайте согласуем следующий шаг.",
    )


def _fake_openai() -> MagicMock:
    proposal = _proposal()
    completion = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    parsed=proposal,
                    refusal=None,
                    content=proposal.model_dump_json(),
                )
            )
        ]
    )
    client = MagicMock()
    client.chat.completions.parse.return_value = completion
    return client


def test_dry_run_creates_pdfs_history_and_log(tmp_path: Path) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path)
    logger = _logger(settings)

    summary = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=True,
        now=_NOW,
    )
    _flush(logger)

    pdfs = _pdf_files(settings.output_dir)
    company_dirs = {path.parent for path in pdfs}
    history_path = settings.logs_dir / "history.csv"
    history = _history_rows(history_path)
    log_text = _log_text(settings.logs_dir)

    assert summary.total == 5
    assert len(summary.created) == 5
    assert summary.failed == []
    assert summary.skipped == []
    assert summary.exit_code == 0
    assert len(pdfs) == 5
    assert len(company_dirs) == 5
    assert all(path.stat().st_size > 0 for path in pdfs)
    assert history[0][0] == "Дата"
    assert len(history) == 6
    assert all(row[-1] == "dry-run" for row in history[1:])
    assert log_text.count(" | success | ") == 5
    assert " | error | " not in log_text


def test_one_pdf_failure_does_not_stop_the_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path)
    logger = _logger(settings)

    def _build_pdf(client, proposal, output_path, *, fonts_dir, on_date):
        if client.company_name == _FAILING_COMPANY:
            raise PdfBuildError("не удалось собрать PDF")
        return build_pdf(
            client,
            proposal,
            output_path,
            fonts_dir=fonts_dir,
            on_date=on_date,
        )

    monkeypatch.setattr("kp_generator.pipeline.build_pdf", _build_pdf)

    summary = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=True,
        now=_NOW,
    )
    _flush(logger)

    history = _history_rows(settings.logs_dir / "history.csv")
    log_text = _log_text(settings.logs_dir)

    assert len(summary.created) == 4
    assert summary.failed == [(_FAILING_COMPANY, "не удалось собрать PDF")]
    assert summary.exit_code == 1
    assert len(_pdf_files(settings.output_dir)) == 4
    assert len(history) == 5
    assert all(row[1] != _FAILING_COMPANY for row in history[1:])
    assert f"{_FAILING_COMPANY} | error | Ошибка: не удалось собрать PDF" in log_text
    assert log_text.count(" | success | ") == 4


def test_invalid_row_is_skipped_and_logged(tmp_path: Path) -> None:
    input_path = tmp_path / "clients.csv"
    input_path.write_text(
        "company_name,contact_person,needs,budget\n"
        "ООО Альфа,Иван Петров,CRM,200000\n"
        ",Мария Ковалева,Автоматизация заявок,150000\n"
        "ООО Бета,Ольга Миронова,Интеграция склада,180000\n",
        encoding="utf-8",
    )
    settings = _settings(tmp_path)
    logger = _logger(settings)

    summary = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=True,
        now=_NOW,
    )
    _flush(logger)

    log_text = _log_text(settings.logs_dir)

    assert summary.total == 3
    assert len(summary.created) == 2
    assert len(summary.skipped) == 1
    assert summary.skipped[0].row_number == 3
    assert summary.exit_code == 1
    assert " | skipped | " in log_text
    assert "Строка 3:" in log_text
    assert log_text.count(" | success | ") == 2


def test_real_mode_uses_one_openai_client_and_records_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(
        tmp_path,
        openai_api_key=SecretStr(_FAKE_API_KEY),
        openai_model="test-pipeline-model",
    )
    logger = _logger(settings)
    fake_client = _fake_openai()
    create_calls = {"count": 0}

    def _create_openai_client(_settings: Settings) -> MagicMock:
        create_calls["count"] += 1
        return fake_client

    monkeypatch.setattr("kp_generator.pipeline.create_openai_client", _create_openai_client)

    summary = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=False,
        now=_NOW,
    )

    history = _history_rows(settings.logs_dir / "history.csv")

    assert summary.exit_code == 0
    assert len(summary.created) == 5
    assert len(_pdf_files(settings.output_dir)) == 5
    assert create_calls["count"] == 1
    assert fake_client.chat.completions.parse.call_count == 5
    assert all(row[-1] == "test-pipeline-model" for row in history[1:])
    assert _FAKE_API_KEY not in _log_text(settings.logs_dir)


def test_real_mode_without_api_key_raises_fatal_error(tmp_path: Path) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path, openai_model="test-pipeline-model")
    logger = _logger(settings)

    with pytest.raises(FatalError, match="OPENAI_API_KEY"):
        run_pipeline(
            input_path,
            output_dir=settings.output_dir,
            settings=settings,
            logger=logger,
            dry_run=False,
            now=_NOW,
        )

    assert _pdf_files(settings.output_dir) == []
    assert not (settings.logs_dir / "history.csv").exists()


def test_missing_input_file_raises_fatal_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    logger = _logger(settings)

    with pytest.raises(FatalError, match="Файл не найден"):
        run_pipeline(
            tmp_path / "missing.csv",
            output_dir=settings.output_dir,
            settings=settings,
            logger=logger,
            dry_run=True,
            now=_NOW,
        )


def test_missing_fonts_raise_fatal_error(tmp_path: Path) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path, fonts_dir=tmp_path / "missing-fonts")
    logger = _logger(settings)

    with pytest.raises(FatalError, match="Не найден файл шрифта"):
        run_pipeline(
            input_path,
            output_dir=settings.output_dir,
            settings=settings,
            logger=logger,
            dry_run=True,
            now=_NOW,
        )

    assert _pdf_files(settings.output_dir) == []
    assert not (settings.logs_dir / "history.csv").exists()


def test_second_run_same_day_adds_suffix_and_history_rows(tmp_path: Path) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path)
    logger = _logger(settings)

    first = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=True,
        now=_NOW,
    )
    second = run_pipeline(
        input_path,
        output_dir=settings.output_dir,
        settings=settings,
        logger=logger,
        dry_run=True,
        now=_NOW,
    )

    pdfs = _pdf_files(settings.output_dir)
    history = _history_rows(settings.logs_dir / "history.csv")

    assert first.exit_code == 0
    assert second.exit_code == 0
    assert len(pdfs) == 10
    assert sum(1 for path in pdfs if path.name.endswith("_2.pdf")) == 5
    assert len(history) == 11


def test_naive_now_raises_value_error(tmp_path: Path) -> None:
    input_path = _copy_sample(tmp_path)
    settings = _settings(tmp_path)
    logger = _logger(settings)

    with pytest.raises(ValueError, match="часовой пояс"):
        run_pipeline(
            input_path,
            output_dir=settings.output_dir,
            settings=settings,
            logger=logger,
            dry_run=True,
            now=datetime(2026, 12, 26, 12, 0, 0),
        )
