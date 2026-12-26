import csv
import logging
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from kp_generator.logger_setup import (
    LOGGER_NAME,
    HistoryRecord,
    append_history,
    close_logging,
    format_history_budget,
    log_generation,
    setup_logging,
)

_MSK = timezone(timedelta(hours=3))
_CREATED_AT = datetime(2026, 12, 26, 11, 36, 0, tzinfo=_MSK)

_FAKE_KEY = "sk-abcdefghijklmnop123"


@pytest.fixture(autouse=True)
def _close_kp_logger() -> Iterator[None]:
    yield
    close_logging(logging.getLogger(LOGGER_NAME))


def _flush(logger: logging.Logger) -> None:
    for handler in logger.handlers:
        handler.flush()


def _read_log(logs_dir: Path) -> str:
    return (logs_dir / "generation.log").read_text(encoding="utf-8")


def test_setup_logging_writes_cyrillic_utf8(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logger = setup_logging(logs_dir, console=False)

    logger.info('Компания ООО "ТехноСтрой"')
    _flush(logger)

    text = _read_log(logs_dir)
    assert 'ООО "ТехноСтрой"' in text
    assert "INFO" in text


@pytest.mark.parametrize(
    ("status", "level_name"),
    [
        ("success", "INFO"),
        ("error", "ERROR"),
        ("skipped", "WARNING"),
    ],
)
def test_log_generation_uses_level_for_status(
    tmp_path: Path,
    status: str,
    level_name: str,
) -> None:
    logs_dir = tmp_path / "logs"
    logger = setup_logging(logs_dir, console=False)
    pdf_path = Path("output") / "ООО_ТехноСтрой" / "KP.pdf"

    log_generation(
        logger,
        company='ООО "ТехноСтрой"',
        status=status,
        pdf_path=pdf_path if status == "success" else None,
        error="нет бюджета" if status != "success" else None,
    )
    _flush(logger)

    line = _read_log(logs_dir).strip().splitlines()[-1]
    assert f"| {level_name} |" in line
    assert 'ООО "ТехноСтрой"' in line
    assert f"| {status} |" in line
    if status == "success":
        assert str(pdf_path) in line
    else:
        assert "Ошибка:" in line


def test_setup_logging_twice_does_not_duplicate_lines(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    setup_logging(logs_dir, console=False)
    logger = setup_logging(logs_dir, console=False)

    logger.info("одна строка")
    _flush(logger)

    text = _read_log(logs_dir)
    assert text.count("одна строка") == 1
    file_handlers = [
        handler for handler in logger.handlers if isinstance(handler, logging.FileHandler)
    ]
    assert len(file_handlers) == 1


def test_setup_logging_console_false_has_no_stream_handler(tmp_path: Path) -> None:
    logger = setup_logging(tmp_path / "logs", console=False)

    stream_handlers = [
        handler for handler in logger.handlers if type(handler) is logging.StreamHandler
    ]
    assert stream_handlers == []
    assert any(isinstance(handler, logging.FileHandler) for handler in logger.handlers)


def test_setup_logging_console_writes_to_stderr(tmp_path: Path) -> None:
    logger = setup_logging(tmp_path / "logs", console=True)

    console_handlers = [
        handler for handler in logger.handlers if type(handler) is logging.StreamHandler
    ]
    assert len(console_handlers) == 1
    assert console_handlers[0].stream is sys.stderr


def test_setup_logging_masks_api_key_in_file(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logger = setup_logging(logs_dir, console=False)

    logger.error(f"bad key {_FAKE_KEY}")
    _flush(logger)

    text = _read_log(logs_dir)
    assert _FAKE_KEY not in text
    assert "sk-***" in text
    assert "bad key" in text


def test_logger_does_not_propagate(tmp_path: Path) -> None:
    logger = setup_logging(tmp_path / "logs", console=False)

    assert logger.name == LOGGER_NAME
    assert logger.propagate is False


def _history_record(**overrides: object) -> HistoryRecord:
    data: dict[str, object] = {
        "created_at": _CREATED_AT,
        "company": 'ООО "ТехноСтрой"',
        "contact": "Мария Ковалева",
        "budget": Decimal("500000"),
        "pdf_path": Path("output") / "ООО_ТехноСтрой" / "KP_ООО_ТехноСтрой_2026-12-26.pdf",
        "model": "dry-run",
    }
    data.update(overrides)
    return HistoryRecord(**data)  # type: ignore[arg-type]


def _read_history_rows(history_path: Path) -> list[list[str]]:
    with history_path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle, delimiter=";"))


def test_append_history_writes_header_and_bom_once(tmp_path: Path) -> None:
    history_path = tmp_path / "logs" / "history.csv"

    for index in range(3):
        append_history(
            history_path,
            _history_record(company=f"Компания {index + 1}"),
        )

    raw = history_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\xef\xbb\xbf") == 1

    text = history_path.read_text(encoding="utf-8-sig")
    assert text.count("Дата;Компания;Контактное лицо;Бюджет;Путь к PDF;Модель") == 1

    rows = _read_history_rows(history_path)
    assert rows[0] == [
        "Дата",
        "Компания",
        "Контактное лицо",
        "Бюджет",
        "Путь к PDF",
        "Модель",
    ]
    assert len(rows) == 4
    assert rows[1][0] == "2026-12-26T11:36:00+03:00"
    assert rows[1][5] == "dry-run"


def test_append_history_round_trips_quotes_and_semicolons(tmp_path: Path) -> None:
    history_path = tmp_path / "history.csv"
    company = 'ООО "Рога; Копыта"'
    contact = 'Анна "И" Петрова'

    append_history(history_path, _history_record(company=company, contact=contact))

    rows = _read_history_rows(history_path)
    assert rows[1][1] == company
    assert rows[1][2] == contact


@pytest.mark.parametrize(
    ("budget", "expected"),
    [
        (Decimal("500000"), "500000"),
        (Decimal("1200000.50"), "1200000,50"),
        (Decimal("1200000.5"), "1200000,50"),
        (Decimal("999"), "999"),
    ],
)
def test_history_budget_formatting(tmp_path: Path, budget: Decimal, expected: str) -> None:
    history_path = tmp_path / "history.csv"

    append_history(history_path, _history_record(budget=budget))

    rows = _read_history_rows(history_path)
    assert rows[1][3] == expected
    assert format_history_budget(budget) == expected


def test_history_record_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="часовой пояс"):
        _history_record(created_at=datetime(2026, 12, 26, 11, 36, 0))


def test_history_csv_is_readable_as_utf8_sig(tmp_path: Path) -> None:
    history_path = tmp_path / "history.csv"
    append_history(history_path, _history_record())

    decoded = history_path.read_bytes().decode("utf-8-sig")
    rows = list(csv.reader(decoded.splitlines(), delimiter=";"))
    assert rows[1][1] == 'ООО "ТехноСтрой"'
    assert rows[1][2] == "Мария Ковалева"
    assert "ТехноСтрой" in decoded
