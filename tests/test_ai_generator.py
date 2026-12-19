from decimal import Decimal

import pytest

from kp_generator.ai_generator import dry_run_proposal
from kp_generator.models import Client, ProposalContent


def _client(**overrides: object) -> Client:
    data: dict[str, object] = {
        "company_name": "ООО Тест",
        "contact_person": "Иван Петров",
        "needs": "CRM",
        "budget": Decimal("500000"),
    }
    data.update(overrides)
    return Client.model_validate(data)


def test_dry_run_proposal_returns_valid_content() -> None:
    client = _client()

    proposal = dry_run_proposal(client)

    assert isinstance(proposal, ProposalContent)
    assert len(proposal.stages) == 3
    dumped = proposal.model_dump_json()
    assert client.company_name in dumped
    assert client.contact_person in dumped
    assert client.needs in dumped
    assert proposal.total_cost == proposal.stages_total()
    assert proposal.total_cost <= client.budget


@pytest.mark.parametrize(
    "budget",
    [
        Decimal("1000"),
        Decimal("777777.77"),
        Decimal("500000"),
        Decimal("1"),
        Decimal("350000.50"),
    ],
)
def test_dry_run_proposal_total_matches_stages_and_fits_budget(budget: Decimal) -> None:
    client = _client(budget=budget)

    proposal = dry_run_proposal(client)

    assert proposal.total_cost == proposal.stages_total()
    assert proposal.total_cost <= client.budget
    assert all(stage.price == stage.price.to_integral_value() for stage in proposal.stages)


def test_dry_run_proposal_is_deterministic() -> None:
    client = _client()

    first = dry_run_proposal(client)
    second = dry_run_proposal(client)

    assert first == second
    assert first.model_dump() == second.model_dump()
