"""Configure generation logging for the proposal pipeline."""

from __future__ import annotations

import logging
import sys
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
