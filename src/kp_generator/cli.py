"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from kp_generator.config import get_settings
from kp_generator.logger_setup import close_logging, setup_logging
from kp_generator.pipeline import FatalError, RunSummary, run_pipeline


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the kp-generator CLI."""
    parser = argparse.ArgumentParser(
        prog="kp-generator",
        description="Генерация персональных коммерческих предложений (PDF) по списку клиентов.",
    )
    parser.add_argument(
        "--input",
        "-i",
        required=True,
        type=Path,
        help="Путь к файлу клиентов в формате CSV или XLSX.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Каталог для сохранения PDF. По умолчанию берётся OUTPUT_DIR или output/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Сформировать КП без обращения к OpenAI API.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    _configure_stdio()
    args = build_parser().parse_args(argv)
    settings = get_settings()
    output_dir = args.output if args.output is not None else settings.output_dir
    logger = setup_logging(settings.logs_dir)
    try:
        try:
            summary = run_pipeline(
                args.input,
                output_dir=output_dir,
                settings=settings,
                logger=logger,
                dry_run=args.dry_run,
                now=datetime.now().astimezone(),
            )
        except FatalError as exc:
            message = str(exc)
            logger.error(message)
            print(message, file=sys.stderr)
            return 2
        _print_summary(summary, settings.logs_dir)
        return summary.exit_code
    finally:
        close_logging(logger)


def _print_summary(summary: RunSummary, logs_dir: Path) -> None:
    """Print the run totals, artifact paths and per-client failures."""
    attempted = len(summary.created) + len(summary.failed)
    print(
        f"Готово: создано {len(summary.created)} из {attempted} КП, "
        f"ошибок: {len(summary.failed)}, пропущено строк: {len(summary.skipped)}"
    )
    print(f"Лог: {Path(logs_dir) / 'generation.log'}")
    print(f"История: {Path(logs_dir) / 'history.csv'}")
    if summary.failed:
        print("Ошибки:")
        for company, error in summary.failed:
            print(f"- {company}: {error}")
    if summary.skipped:
        print("Пропущенные строки:")
        for row_error in summary.skipped:
            print(f"- {row_error.message}")


def _configure_stdio() -> None:
    """Use UTF-8 on Windows consoles so Cyrillic summaries print correctly."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError, AttributeError):
            continue


if __name__ == "__main__":
    raise SystemExit(main())
