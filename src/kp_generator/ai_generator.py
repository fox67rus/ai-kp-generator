"""Generate commercial proposal text via OpenAI or a dry-run stub."""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

from kp_generator.models import Client, ProposalContent, WorkStage

_DRY_RUN_BUDGET_SHARE = Decimal("0.90")
_DRY_RUN_STAGE_SHARES = (Decimal("0.30"), Decimal("0.50"))
_WHOLE_RUBLE = Decimal("1")


class GenerationError(Exception):
    """Raised when a proposal cannot be generated."""


def dry_run_proposal(client: Client) -> ProposalContent:
    """Return a deterministic proposal stub without calling the OpenAI API.

    Stage prices are 30% and 50% of 90% of the client budget, quantized down
    to whole rubles; the last stage takes the remainder so the total is exact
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
            f"уложившись в бюджет {client.budget} руб."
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
    """Split 90% of the budget into three whole-ruble stage prices."""
    pool = (budget * _DRY_RUN_BUDGET_SHARE).quantize(_WHOLE_RUBLE, rounding=ROUND_DOWN)
    first = (pool * _DRY_RUN_STAGE_SHARES[0]).quantize(_WHOLE_RUBLE, rounding=ROUND_DOWN)
    second = (pool * _DRY_RUN_STAGE_SHARES[1]).quantize(_WHOLE_RUBLE, rounding=ROUND_DOWN)
    third = pool - first - second
    return first, second, third
