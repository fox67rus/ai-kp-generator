from decimal import Decimal

import openai
import pytest
from openai.lib._pydantic import to_strict_json_schema
from pydantic import ValidationError

from kp_generator.models import Client, ProposalContent, WorkStage


def _stage(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "name": "Анализ",
        "description": "Сбор требований и аудит текущих процессов",
        "duration": "1 неделя",
        "price": Decimal("50000"),
    }
    data.update(overrides)
    return data


def _proposal(*, stage_count: int = 3, **overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "title": "Коммерческое предложение для ООО Север",
        "greeting": "Здравствуйте, Анна!",
        "problem_summary": "Нужна автоматизация обработки заявок.",
        "solution": "Внедрим CRM и настроим воронку продаж.",
        "stages": [_stage(name=f"Этап {index}") for index in range(1, stage_count + 1)],
        "total_cost": Decimal("150000"),
        "benefits": ["Сокращение ручной работы", "Прозрачная отчётность"],
        "call_to_action": "Давайте созвонимся на этой неделе.",
    }
    data.update(overrides)
    return data


def test_client_accepts_valid_data() -> None:
    client = Client(
        company_name="  ООО Север  ",
        contact_person="Анна Смирнова",
        needs="Автоматизация заявок",
        budget=Decimal("200000"),
        row_number=2,
    )

    assert client.company_name == "ООО Север"
    assert client.budget == Decimal("200000")
    assert client.row_number == 2


@pytest.mark.parametrize("budget", [Decimal("0"), Decimal("-1"), 0, -10])
def test_client_rejects_non_positive_budget(budget: Decimal | int) -> None:
    with pytest.raises(ValidationError):
        Client(
            company_name="ООО Север",
            contact_person="Анна Смирнова",
            needs="Автоматизация заявок",
            budget=budget,
        )


@pytest.mark.parametrize("field", ["company_name", "contact_person", "needs"])
@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_client_rejects_empty_or_whitespace_strings(field: str, value: str) -> None:
    payload = {
        "company_name": "ООО Север",
        "contact_person": "Анна Смирнова",
        "needs": "Автоматизация заявок",
        "budget": Decimal("200000"),
    }
    payload[field] = value

    with pytest.raises(ValidationError):
        Client.model_validate(payload)


@pytest.mark.parametrize("stage_count", [3, 4])
def test_proposal_accepts_three_or_four_stages(stage_count: int) -> None:
    proposal = ProposalContent.model_validate(_proposal(stage_count=stage_count))

    assert len(proposal.stages) == stage_count


@pytest.mark.parametrize("stage_count", [2, 5])
def test_proposal_rejects_two_or_five_stages(stage_count: int) -> None:
    with pytest.raises(ValidationError):
        ProposalContent.model_validate(_proposal(stage_count=stage_count))


@pytest.mark.parametrize(
    "field",
    ["title", "greeting", "problem_summary", "solution", "call_to_action"],
)
@pytest.mark.parametrize("value", ["", "   "])
def test_proposal_rejects_empty_or_whitespace_strings(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        ProposalContent.model_validate(_proposal(**{field: value}))


@pytest.mark.parametrize("field", ["name", "description", "duration"])
@pytest.mark.parametrize("value", ["", "   "])
def test_work_stage_rejects_empty_or_whitespace_strings(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        WorkStage.model_validate(_stage(**{field: value}))


def test_work_stage_rejects_negative_price() -> None:
    with pytest.raises(ValidationError):
        WorkStage.model_validate(_stage(price=Decimal("-1")))


def test_proposal_rejects_empty_benefits() -> None:
    with pytest.raises(ValidationError):
        ProposalContent.model_validate(_proposal(benefits=[]))


def test_proposal_rejects_whitespace_benefit() -> None:
    with pytest.raises(ValidationError):
        ProposalContent.model_validate(_proposal(benefits=["  "]))


def test_stages_total_sums_stage_prices() -> None:
    proposal = ProposalContent.model_validate(
        _proposal(
            stages=[
                _stage(price=Decimal("10000")),
                _stage(price=Decimal("20000.50")),
                _stage(price=Decimal("30000")),
            ]
        )
    )

    assert proposal.stages_total() == Decimal("60000.50")


def test_proposal_content_strict_json_schema() -> None:
    schema = to_strict_json_schema(ProposalContent)

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "title",
        "greeting",
        "problem_summary",
        "solution",
        "stages",
        "total_cost",
        "benefits",
        "call_to_action",
    }
    assert schema["properties"]["stages"]["minItems"] == 3
    assert schema["properties"]["stages"]["maxItems"] == 4

    total_cost_schema = schema["properties"]["total_cost"]
    assert total_cost_schema["type"] == "number"
    assert total_cost_schema["minimum"] == 0
    assert "anyOf" not in total_cost_schema

    price_schema = schema["$defs"]["WorkStage"]["properties"]["price"]
    assert price_schema["type"] == "number"
    assert price_schema["minimum"] == 0
    assert "anyOf" not in price_schema

    tool = openai.pydantic_function_tool(ProposalContent)
    assert tool["type"] == "function"
    assert tool["function"]["strict"] is True
    assert tool["function"]["parameters"]["additionalProperties"] is False


def test_proposal_parses_json_number_as_decimal() -> None:
    payload = _proposal(
        total_cost=150000.5,
        stages=[
            _stage(name="Этап 1", price=150000.5),
            _stage(name="Этап 2"),
            _stage(name="Этап 3"),
        ],
    )

    proposal = ProposalContent.model_validate(payload)

    assert proposal.total_cost == Decimal("150000.5")
    assert isinstance(proposal.total_cost, Decimal)
    assert proposal.stages[0].price == Decimal("150000.5")
    assert isinstance(proposal.stages[0].price, Decimal)
