"""Configure generation logging and the proposal history registry."""

from __future__ import annotations

import csv
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from kp_generator.ai_generator import redact_api_keys

LOGGER_NAME = "kp_generator"
_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
_HANDLER_MARK = "_kp_generator_handler"
_STATUS_LEVELS = {
    "success": logging.INFO,
    "error": logging.ERROR,
    "skipped": logging.WARNING,
}
_HISTORY_HEADER = (
    "Дата",
    "Компания",
    "Контактное лицо",
    "Бюджет",
    "Путь к PDF",
    "Модель",
)
_UTF8_BOM = "\ufeff"
_BUDGET_QUANTUM = Decimal("0.01")


class SecretMaskFilter(logging.Filter):
    """Mask API-key-like tokens in the final log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the record message with secrets redacted."""
        record.msg = redact_api_keys(record.getMessage())
        record.args = ()
        return True


def setup_logging(
    logs_dir: Path,
    *,
    console: bool = True,
    level: int = logging.INFO,
) -> logging.Logger:
    """Configure the ``kp_generator`` logger for file and optional console output.

    Creates ``logs_dir`` if needed and appends to ``generation.log`` as UTF-8.
    Repeated calls close handlers previously added by this function so log
    lines are not duplicated. The logger does not propagate to the root logger.
    """
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_NAME)
    close_logging(logger)
    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)
    secret_filter = SecretMaskFilter()

    file_handler = logging.FileHandler(
        logs_dir / "generation.log",
        mode="a",
        encoding="utf-8",
    )
    _attach_handler(logger, file_handler, formatter, secret_filter, level)

    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        _attach_handler(logger, console_handler, formatter, secret_filter, level)

    return logger


def close_logging(logger: logging.Logger) -> None:
    """Close and remove handlers previously added by ``setup_logging``.

    Needed on Windows so temporary log files can be deleted in tests.
    """
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            logger.removeHandler(handler)
            handler.close()


def log_generation(
    logger: logging.Logger,
    *,
    company: str,
    status: str,
    pdf_path: Path | None = None,
    error: str | None = None,
) -> None:
    """Write one generation line for a client.

    ``status`` is ``success``, ``error`` or ``skipped``. Successful proposals
    are logged at INFO, failures at ERROR and skipped rows at WARNING.
    Failures belong in ``generation.log`` only; ``history.csv`` is a registry
    of created proposals and is not written here.
    """
    try:
        level = _STATUS_LEVELS[status]
    except KeyError as exc:
        raise ValueError(f"Неизвестный статус генерации: {status}") from exc

    parts = [company, status]
    if pdf_path is not None:
        parts.append(str(pdf_path))
    if error:
        parts.append(f"Ошибка: {error}")
    logger.log(level, " | ".join(parts))


@dataclass(frozen=True)
class HistoryRecord:
    """One successful proposal stored in ``history.csv``.

    ``created_at`` must be timezone-aware. ``model`` is the OpenAI model name
    or ``dry-run`` when the caller generated a stub without the API.
    """

    created_at: datetime
    company: str
    contact: str
    budget: Decimal
    pdf_path: Path
    model: str

    def __post_init__(self) -> None:
        """Reject naive timestamps so history dates always include an offset."""
        if (
            self.created_at.tzinfo is None
            or self.created_at.tzinfo.utcoffset(self.created_at) is None
        ):
            raise ValueError("created_at должен содержать часовой пояс")


def append_history(history_path: Path, record: HistoryRecord) -> None:
    """Append one successful proposal to the Excel-friendly history registry.

    Writes a UTF-8 BOM and the header only when the file is created or empty.
    Failed and skipped clients are not stored here; they are recorded only in
    ``generation.log``.
    """
    history_path = Path(history_path)
    history_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not history_path.exists() or history_path.stat().st_size == 0
    mode = "w" if write_header else "a"
    with history_path.open(mode, encoding="utf-8", newline="") as handle:
        if write_header:
            handle.write(_UTF8_BOM)
        writer = csv.writer(handle, delimiter=";")
        if write_header:
            writer.writerow(_HISTORY_HEADER)
        writer.writerow(_history_row(record))


def format_history_budget(budget: Decimal) -> str:
    """Format a budget for Excel RU: comma decimals and no thousands separator."""
    quantized = Decimal(budget).quantize(_BUDGET_QUANTUM)
    if quantized == quantized.to_integral_value():
        return str(int(quantized))
    whole, fraction = format(quantized, "f").split(".")
    return f"{whole},{fraction}"


def _history_row(record: HistoryRecord) -> tuple[str, str, str, str, str, str]:
    """Convert a history record to CSV cells."""
    return (
        record.created_at.isoformat(timespec="seconds"),
        record.company,
        record.contact,
        format_history_budget(record.budget),
        str(record.pdf_path),
        record.model,
    )


def _attach_handler(
    logger: logging.Logger,
    handler: logging.Handler,
    formatter: logging.Formatter,
    secret_filter: logging.Filter,
    level: int,
) -> None:
    """Mark, configure and attach a handler created by ``setup_logging``."""
    setattr(handler, _HANDLER_MARK, True)
    handler.setLevel(level)
    handler.setFormatter(formatter)
    handler.addFilter(secret_filter)
    logger.addHandler(handler)
