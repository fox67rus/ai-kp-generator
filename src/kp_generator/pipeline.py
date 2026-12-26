"""Run the end-to-end commercial proposal generation pipeline."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openai import OpenAI

from kp_generator.ai_generator import (
    GenerationError,
    create_openai_client,
    dry_run_proposal,
    generate_proposal,
    redact_api_keys,
)
from kp_generator.config import Settings
from kp_generator.loader import LoaderError, RowError, load_clients
from kp_generator.logger_setup import HistoryRecord, append_history, log_generation
from kp_generator.models import Client, ProposalContent
from kp_generator.pdf_builder import PdfBuildError, build_pdf, register_fonts
from kp_generator.storage import build_output_path

_CLIENT_ERRORS = (GenerationError, PdfBuildError, OSError, ValueError)


class FatalError(Exception):
    """Raised when the whole run must stop before clients are processed."""


@dataclass(frozen=True)
class RunSummary:
    """Outcome of a completed pipeline run.

    ``total`` is the number of data rows considered: valid clients plus
    skipped invalid rows. ``created`` lists PDF paths, ``failed`` lists
    ``(company, error)`` pairs, and ``skipped`` lists loader row errors.
    """

    total: int
    created: list[Path]
    failed: list[tuple[str, str]]
    skipped: list[RowError]

    @property
    def exit_code(self) -> int:
        """Return 0 when every considered row produced a PDF, otherwise 1."""
        if self.failed or self.skipped:
            return 1
        return 0


def run_pipeline(
    input_path: Path,
    *,
    output_dir: Path,
    settings: Settings,
    logger: logging.Logger,
    dry_run: bool,
    now: datetime,
) -> RunSummary:
    """Load clients and write a PDF proposal for each valid row.

    ``now`` must be timezone-aware. A missing input file, missing OpenAI
    credentials in real mode, or missing fonts raise ``FatalError`` before
    any client is processed. A failure for one client is logged and does
    not stop the rest of the batch.
    """
    _require_aware_datetime(now)
    on_date = now.date()

    try:
        load_result = load_clients(Path(input_path))
    except LoaderError as exc:
        raise FatalError(str(exc)) from exc

    openai_client: OpenAI | None = None
    if not dry_run:
        try:
            openai_client = create_openai_client(settings)
        except GenerationError as exc:
            raise FatalError(str(exc)) from exc

    try:
        register_fonts(settings.fonts_dir)
    except PdfBuildError as exc:
        raise FatalError(str(exc)) from exc

    skipped = list(load_result.errors)
    for row_error in skipped:
        log_generation(
            logger,
            company=f"строка {row_error.row_number}",
            status="skipped",
            error=_skipped_row_message(row_error),
        )

    created: list[Path] = []
    failed: list[tuple[str, str]] = []
    history_path = Path(settings.logs_dir) / "history.csv"
    history_model = "dry-run" if dry_run else (settings.openai_model or "dry-run")

    for client in load_result.clients:
        try:
            pdf_path = _process_client(
                client,
                output_dir=Path(output_dir),
                settings=settings,
                dry_run=dry_run,
                openai_client=openai_client,
                now=now,
                on_date=on_date,
                history_path=history_path,
                history_model=history_model,
            )
        except _CLIENT_ERRORS as exc:
            error_text = str(exc)
            _record_client_failure(logger, failed, client.company_name, error_text)
            continue
        except Exception as exc:
            # Last-resort isolation: an unexpected error must not abort the batch.
            # Log only the type and a redacted message; never attach a traceback.
            error_text = f"{type(exc).__name__}: {redact_api_keys(str(exc))}"
            _record_client_failure(logger, failed, client.company_name, error_text)
            continue

        log_generation(
            logger,
            company=client.company_name,
            status="success",
            pdf_path=pdf_path,
        )
        created.append(pdf_path)

    return RunSummary(
        total=len(load_result.clients) + len(skipped),
        created=created,
        failed=failed,
        skipped=skipped,
    )


def _process_client(
    client: Client,
    *,
    output_dir: Path,
    settings: Settings,
    dry_run: bool,
    openai_client: OpenAI | None,
    now: datetime,
    on_date: date,
    history_path: Path,
    history_model: str,
) -> Path:
    """Generate, render and record one proposal; return the PDF path."""
    proposal = _proposal_for_client(
        client,
        dry_run=dry_run,
        openai_client=openai_client,
        model=settings.openai_model,
    )
    pdf_path = build_output_path(output_dir, client.company_name, on_date)
    build_pdf(
        client,
        proposal,
        pdf_path,
        fonts_dir=settings.fonts_dir,
        on_date=on_date,
    )
    append_history(
        history_path,
        HistoryRecord(
            created_at=now,
            company=client.company_name,
            contact=client.contact_person,
            budget=client.budget,
            pdf_path=pdf_path,
            model=history_model,
        ),
    )
    return pdf_path


def _proposal_for_client(
    client: Client,
    *,
    dry_run: bool,
    openai_client: OpenAI | None,
    model: str | None,
) -> ProposalContent:
    """Return a dry-run stub or a model-generated proposal."""
    if dry_run:
        return dry_run_proposal(client)
    if openai_client is None or model is None:
        raise GenerationError("Клиент OpenAI не создан: проверьте OPENAI_API_KEY и OPENAI_MODEL.")
    return generate_proposal(client, openai_client=openai_client, model=model)


def _record_client_failure(
    logger: logging.Logger,
    failed: list[tuple[str, str]],
    company: str,
    error_text: str,
) -> None:
    """Log a per-client error without a traceback and remember it in the summary."""
    log_generation(logger, company=company, status="error", error=error_text)
    failed.append((company, error_text))


def _skipped_row_message(row_error: RowError) -> str:
    """Return a skipped-row message that always starts with ``Строка N:``."""
    prefix = f"Строка {row_error.row_number}:"
    if row_error.message.startswith(prefix) or row_error.message.startswith("Строка "):
        return row_error.message
    return f"{prefix} {row_error.message}"


def _require_aware_datetime(now: datetime) -> None:
    """Reject naive timestamps so history dates always include an offset."""
    if now.tzinfo is None or now.tzinfo.utcoffset(now) is None:
        raise ValueError("now должен содержать часовой пояс")
