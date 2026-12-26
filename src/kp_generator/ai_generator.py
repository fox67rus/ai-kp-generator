"""Generate commercial proposal text via OpenAI or a dry-run stub."""

from __future__ import annotations

import re
from decimal import ROUND_DOWN, Decimal
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    ContentFilterFinishReasonError,
    LengthFinishReasonError,
    OpenAI,
    RateLimitError,
)
from pydantic import ValidationError

from kp_generator.config import Settings
from kp_generator.formatting import format_money
from kp_generator.models import Client, ProposalContent, WorkStage

_DRY_RUN_BUDGET_SHARE = Decimal("0.90")
_DRY_RUN_STAGE_SHARES = (Decimal("0.30"), Decimal("0.50"))
_WHOLE_RUBLE = Decimal("1")
_THOUSAND_RUBLES = Decimal("1000")
_ROUND_POOL_FROM = Decimal("10000")
_OPENAI_TIMEOUT_SECONDS = 60
_OPENAI_MAX_RETRIES = 2
_API_ERROR_DETAIL_LIMIT = 300
_API_KEY_RE = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")


def redact_api_keys(text: str) -> str:
    """Replace API-key-like tokens with a masked placeholder."""
    return _API_KEY_RE.sub("sk-***", text)


SYSTEM_PROMPT = """\
Ты составляешь персональное коммерческое предложение (КП) на русском языке \
для небольшой B2B-сервисной компании.

Правила:
- Обращайся к контактному лицу по имени из поля contact_person.
- Опиши проблему и решение строго на основе потребностей клиента из поля needs.
- Предложи 3 или 4 этапа работ с реалистичными сроками и ценами в рублях.
- Поле total_cost ДОЛЖНО быть равно сумме цен этапов и НЕ ДОЛЖНО превышать бюджет клиента.
- Не выдумывай факты о клиенте, которых нет во входных данных.
- Выгоды должны описывать ценность для клиента и не должны упоминать бюджет, \
цену или то, насколько предложение ниже бюджета.
- Соблюдай деловой тон.
- Пиши все тексты предложения на русском языке.
"""


class GenerationError(Exception):
    """Raised when a proposal cannot be generated."""


def create_openai_client(settings: Settings) -> OpenAI:
    """Build an OpenAI client from settings.

    Raises ``GenerationError`` when ``OPENAI_API_KEY`` or ``OPENAI_MODEL`` is
    missing. ``base_url`` is passed only when ``OPENAI_BASE_URL`` is set.
    """
    if settings.openai_api_key is None:
        raise GenerationError(
            "Не задан OPENAI_API_KEY. Укажите ключ API в переменной окружения OPENAI_API_KEY."
        )
    if settings.openai_model is None:
        raise GenerationError(
            "Не задан OPENAI_MODEL. Укажите модель в переменной окружения OPENAI_MODEL."
        )

    client_kwargs: dict[str, object] = {
        "api_key": settings.openai_api_key.get_secret_value(),
        "timeout": _OPENAI_TIMEOUT_SECONDS,
        "max_retries": _OPENAI_MAX_RETRIES,
    }
    if settings.openai_base_url is not None:
        client_kwargs["base_url"] = settings.openai_base_url
    return OpenAI(**client_kwargs)


def build_messages(client: Client) -> list[dict]:
    """Build chat messages with the system prompt and the client data."""
    user_content = (
        "Составь коммерческое предложение для клиента.\n"
        f"Компания: {client.company_name}\n"
        f"Контактное лицо: {client.contact_person}\n"
        f"Потребности: {client.needs}\n"
        f"Бюджет: {client.budget} руб."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def generate_proposal(client: Client, *, openai_client: OpenAI, model: str) -> ProposalContent:
    """Generate a structured proposal for one client via chat.completions.parse.

    Does not pass ``temperature``. Maps SDK, refusal and schema errors to
    ``GenerationError``. If ``total_cost`` does not equal the sum of stage
    prices or exceeds the client budget, retries once with a correction
    message that includes the actual numbers.
    """
    messages = build_messages(client)
    last_issues: list[str] = []

    for attempt in range(2):
        proposal, assistant_content = _parse_proposal(
            openai_client,
            model=model,
            messages=messages,
        )
        issues = _proposal_budget_issues(proposal, client)
        if not issues:
            return proposal
        last_issues = issues
        if attempt == 0:
            messages = [
                *messages,
                {"role": "assistant", "content": assistant_content},
                {
                    "role": "user",
                    "content": _correction_message(proposal, client, issues),
                },
            ]

    raise GenerationError(
        "Предложение не прошло проверку бюджета после повторного запроса: " + " ".join(last_issues)
    )


def dry_run_proposal(client: Client) -> ProposalContent:
    """Return a deterministic proposal stub without calling the OpenAI API.

    Stage prices are 30% and 50% of 90% of the client budget. When that pool
    is at least 10 000 rubles it is rounded down to thousands, otherwise to
    whole rubles; the last stage takes the remainder so the total is exact
    and never exceeds the budget.
    """
    prices = _dry_run_stage_prices(client.budget)
    total_cost = sum(prices, start=Decimal("0"))
    stages = [
        WorkStage(
            name="Анализ и проектирование",
            description=(
                f"Уточняем задачу «{client.needs}» для {client.company_name} "
                "и фиксируем план работ."
            ),
            duration="1 неделя",
            price=prices[0],
        ),
        WorkStage(
            name="Внедрение решения",
            description=(
                f"Реализуем решение по запросу «{client.needs}» "
                f"для контактного лица {client.contact_person}."
            ),
            duration="3 недели",
            price=prices[1],
        ),
        WorkStage(
            name="Запуск и сопровождение",
            description=(
                f"Запускаем результат для {client.company_name} и передаём его "
                f"{client.contact_person}."
            ),
            duration="1 неделя",
            price=prices[2],
        ),
    ]
    return ProposalContent(
        title=f"Коммерческое предложение для {client.company_name}",
        greeting=f"Здравствуйте, {client.contact_person}!",
        problem_summary=f"Компания {client.company_name} описала потребность: {client.needs}.",
        solution=(
            f"Предлагаем закрыть задачу «{client.needs}» поэтапно, "
            f"уложившись в бюджет {format_money(client.budget)}."
        ),
        stages=stages,
        total_cost=total_cost,
        benefits=[
            f"Решение опирается на потребности {client.company_name}: {client.needs}.",
            f"Контактное лицо {client.contact_person} получает понятный план и сроки.",
        ],
        call_to_action=(
            f"{client.contact_person}, давайте согласуем следующий шаг по задаче «{client.needs}»."
        ),
    )


def _dry_run_stage_prices(budget: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Split 90% of the budget into three stage prices with an exact remainder."""
    pool = (budget * _DRY_RUN_BUDGET_SHARE).quantize(_WHOLE_RUBLE, rounding=ROUND_DOWN)
    quantum = _THOUSAND_RUBLES if pool >= _ROUND_POOL_FROM else _WHOLE_RUBLE
    pool = _round_down_to(pool, quantum)
    first = _round_down_to(pool * _DRY_RUN_STAGE_SHARES[0], quantum)
    second = _round_down_to(pool * _DRY_RUN_STAGE_SHARES[1], quantum)
    third = pool - first - second
    return first, second, third


def _round_down_to(amount: Decimal, quantum: Decimal) -> Decimal:
    """Round a non-negative amount down to a multiple of ``quantum``."""
    return (amount // quantum) * quantum


def _parse_proposal(
    openai_client: OpenAI,
    *,
    model: str,
    messages: list[dict],
) -> tuple[ProposalContent, str]:
    """Call structured parse and return a validated proposal with assistant text."""
    try:
        completion = openai_client.chat.completions.parse(
            model=model,
            messages=messages,
            response_format=ProposalContent,
        )
    except APITimeoutError as exc:
        raise GenerationError(
            "Превышено время ожидания ответа OpenAI API. Повторите попытку позже."
        ) from exc
    except APIConnectionError as exc:
        raise GenerationError(
            "Не удалось подключиться к OpenAI API. Проверьте сеть и OPENAI_BASE_URL."
        ) from exc
    except AuthenticationError as exc:
        raise GenerationError(
            "Ошибка аутентификации OpenAI API (401). Проверьте OPENAI_API_KEY."
        ) from exc
    except RateLimitError as exc:
        raise GenerationError(
            "Превышен лимит запросов OpenAI API (429). Повторите попытку позже."
        ) from exc
    except APIStatusError as exc:
        raise GenerationError(_status_error_message(exc)) from exc
    except LengthFinishReasonError as exc:
        raise GenerationError("Ответ модели обрезан: достигнут лимит длины.") from exc
    except ContentFilterFinishReasonError as exc:
        raise GenerationError("Ответ модели отклонён фильтром содержимого.") from exc
    except ValidationError as exc:
        raise GenerationError(
            "Ответ модели не соответствует схеме коммерческого предложения."
        ) from exc
    except APIError as exc:
        raise GenerationError("Ошибка при обращении к OpenAI API.") from exc

    proposal = _proposal_from_completion(completion)
    return proposal, _assistant_content(completion, proposal)


def _proposal_from_completion(completion: Any) -> ProposalContent:
    """Extract ProposalContent from a parse() result or raise GenerationError."""
    choices = getattr(completion, "choices", None)
    if not choices:
        raise GenerationError("Модель не вернула варианты ответа.")

    message = choices[0].message
    refusal = getattr(message, "refusal", None)
    if refusal:
        raise GenerationError(f"Модель отказалась сформировать предложение: {refusal}")

    parsed = getattr(message, "parsed", None)
    if parsed is None:
        raise GenerationError("Модель не вернула структурированное коммерческое предложение.")
    if isinstance(parsed, ProposalContent):
        return parsed
    try:
        return ProposalContent.model_validate(parsed)
    except ValidationError as exc:
        raise GenerationError(
            "Ответ модели не соответствует схеме коммерческого предложения."
        ) from exc


def _assistant_content(completion: Any, proposal: ProposalContent) -> str:
    """Return the assistant text to replay on a budget-correction retry."""
    content = getattr(completion.choices[0].message, "content", None)
    if isinstance(content, str) and content.strip():
        return content
    return proposal.model_dump_json()


def _correction_message(
    proposal: ProposalContent,
    client: Client,
    issues: list[str],
) -> str:
    """Explain budget or total mismatches with the actual numbers."""
    return (
        "Предыдущий ответ нарушает ограничения стоимости. "
        + " ".join(issues)
        + f" Бюджет клиента: {client.budget}. "
        f"Сумма этапов: {proposal.stages_total()}. "
        f"total_cost: {proposal.total_cost}. "
        "Исправь предложение: total_cost должен быть равен сумме цен этапов "
        f"и не превышать бюджет {client.budget}."
    )


def _status_error_message(exc: APIStatusError) -> str:
    """Build a Russian API status error, including a redacted server detail."""
    detail = _safe_api_error_detail(exc.message)
    if detail:
        return f"OpenAI API вернул ошибку со статусом {exc.status_code}: {detail}"
    return f"OpenAI API вернул ошибку со статусом {exc.status_code}."


def _safe_api_error_detail(message: str | None) -> str:
    """Redact API-key-like tokens and truncate server error text."""
    if not message:
        return ""
    redacted = redact_api_keys(message.strip())
    if len(redacted) <= _API_ERROR_DETAIL_LIMIT:
        return redacted
    return redacted[:_API_ERROR_DETAIL_LIMIT].rstrip() + "…"


def _proposal_budget_issues(proposal: ProposalContent, client: Client) -> list[str]:
    """Return human-readable budget and total mismatches, if any."""
    issues: list[str] = []
    stages_total = proposal.stages_total()
    if proposal.total_cost != stages_total:
        issues.append(f"total_cost={proposal.total_cost} не равен сумме этапов {stages_total}.")
    if proposal.total_cost > client.budget:
        issues.append(f"total_cost={proposal.total_cost} превышает бюджет клиента {client.budget}.")
    return issues
