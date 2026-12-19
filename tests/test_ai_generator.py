from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr

from kp_generator.ai_generator import GenerationError, create_openai_client, dry_run_proposal
from kp_generator.config import Settings
from kp_generator.models import Client, ProposalContent

_FAKE_API_KEY = "sk-fake-test-key-do-not-leak"
_SETTINGS_ENV_VARS = (
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
)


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


def test_dry_run_proposal_does_not_create_openai_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbidden_openai(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("OpenAI client must not be created in dry-run")

    monkeypatch.setattr("kp_generator.ai_generator.OpenAI", _forbidden_openai)

    proposal = dry_run_proposal(_client())

    assert proposal.total_cost == proposal.stages_total()


@pytest.fixture
def isolated_settings_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Load Settings without inherited OpenAI environment values."""
    monkeypatch.chdir(tmp_path)
    for name in _SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _settings(**overrides: object) -> Settings:
    data: dict[str, object] = {
        "openai_api_key": SecretStr(_FAKE_API_KEY),
        "openai_model": "test-model",
        "openai_base_url": None,
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)


def test_create_openai_client_requires_api_key(isolated_settings_env: Path) -> None:
    settings = _settings(openai_api_key=None)

    with pytest.raises(GenerationError, match="OPENAI_API_KEY") as exc_info:
        create_openai_client(settings)

    assert _FAKE_API_KEY not in str(exc_info.value)


def test_create_openai_client_requires_model(isolated_settings_env: Path) -> None:
    settings = _settings(openai_model=None)

    with pytest.raises(GenerationError, match="OPENAI_MODEL") as exc_info:
        create_openai_client(settings)

    assert _FAKE_API_KEY not in str(exc_info.value)


def test_create_openai_client_uses_base_url_when_set(isolated_settings_env: Path) -> None:
    settings = _settings(openai_base_url="https://proxy.example.test/v1")

    client = create_openai_client(settings)

    assert str(client.base_url).rstrip("/") == "https://proxy.example.test/v1"
    assert client.timeout == 60
    assert client.max_retries == 2
    assert _FAKE_API_KEY not in repr(client)


def test_create_openai_client_omits_base_url_when_unset(isolated_settings_env: Path) -> None:
    client = create_openai_client(_settings())

    assert "api.openai.com" in str(client.base_url)
    assert client.timeout == 60
    assert client.max_retries == 2
