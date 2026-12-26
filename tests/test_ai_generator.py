from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx2
import pytest
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    ContentFilterFinishReasonError,
    LengthFinishReasonError,
    RateLimitError,
)
from pydantic import SecretStr, ValidationError

from kp_generator.ai_generator import (
    SYSTEM_PROMPT,
    GenerationError,
    build_messages,
    create_openai_client,
    dry_run_proposal,
    generate_proposal,
)
from kp_generator.config import Settings
from kp_generator.models import Client, ProposalContent, WorkStage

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


def test_dry_run_proposal_formats_budget_in_solution() -> None:
    proposal = dry_run_proposal(_client())

    assert "500 000 ₽" in proposal.solution
    assert "500000 руб." not in proposal.solution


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


@pytest.mark.parametrize(
    "budget",
    [
        Decimal("100000"),
        Decimal("350000"),
        Decimal("777777.77"),
        Decimal("1200000"),
    ],
)
def test_dry_run_proposal_rounds_large_budget_prices_to_thousands(budget: Decimal) -> None:
    proposal = dry_run_proposal(_client(budget=budget))

    assert proposal.total_cost == proposal.stages_total()
    assert proposal.total_cost <= budget
    assert all(stage.price % Decimal("1000") == 0 for stage in proposal.stages)
    assert proposal.total_cost % Decimal("1000") == 0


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


def _stage(**overrides: object) -> WorkStage:
    data: dict[str, object] = {
        "name": "Анализ",
        "description": "Сбор требований и аудит текущих процессов",
        "duration": "1 неделя",
        "price": Decimal("100000"),
    }
    data.update(overrides)
    return WorkStage.model_validate(data)


def _proposal(**overrides: object) -> ProposalContent:
    data: dict[str, object] = {
        "title": "Коммерческое предложение для ООО Тест",
        "greeting": "Здравствуйте, Иван Петров!",
        "problem_summary": "Нужна CRM.",
        "solution": "Внедрим CRM под задачи компании.",
        "stages": [
            _stage(name="Этап 1", price=Decimal("100000")),
            _stage(name="Этап 2", price=Decimal("150000")),
            _stage(name="Этап 3", price=Decimal("50000")),
        ],
        "total_cost": Decimal("300000"),
        "benefits": ["Прозрачные сроки", "Понятная стоимость"],
        "call_to_action": "Давайте согласуем следующий шаг.",
    }
    data.update(overrides)
    return ProposalContent.model_validate(data)


def _completion(
    *,
    parsed: ProposalContent | None = None,
    refusal: str | None = None,
    content: str | None = None,
) -> SimpleNamespace:
    message = SimpleNamespace(parsed=parsed, refusal=refusal, content=content)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _fake_openai(completion: object | None = None) -> MagicMock:
    client = MagicMock()
    if completion is not None:
        client.chat.completions.parse.return_value = completion
    return client


def _http_request() -> httpx2.Request:
    return httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")


def _http_response(status_code: int) -> httpx2.Response:
    return httpx2.Response(status_code, request=_http_request())


def test_system_prompt_requires_client_value_benefits() -> None:
    prompt = SYSTEM_PROMPT.lower()
    assert "выгоды" in prompt
    assert "ценность для клиента" in prompt
    assert "бюджет" in prompt
    assert "ниже бюджета" in prompt


def test_build_messages_include_client_data() -> None:
    client = _client()

    messages = build_messages(client)

    assert messages[0]["role"] == "system"
    user_text = messages[1]["content"]
    assert client.contact_person in user_text
    assert client.needs in user_text
    assert str(client.budget) in user_text
    assert client.company_name in user_text


def test_generate_proposal_success_path() -> None:
    client = _client()
    proposal = _proposal()
    openai_client = _fake_openai(_completion(parsed=proposal, content=proposal.model_dump_json()))

    result = generate_proposal(client, openai_client=openai_client, model="test-model")

    assert result == proposal
    openai_client.chat.completions.parse.assert_called_once()
    kwargs = openai_client.chat.completions.parse.call_args.kwargs
    assert kwargs["model"] == "test-model"
    assert kwargs["response_format"] is ProposalContent
    assert "temperature" not in kwargs
    messages_text = str(kwargs["messages"])
    assert client.contact_person in messages_text
    assert client.needs in messages_text
    assert str(client.budget) in messages_text


def test_generate_proposal_refusal_raises_generation_error() -> None:
    openai_client = _fake_openai(_completion(parsed=None, refusal="Не могу помочь с этим запросом"))

    with pytest.raises(GenerationError, match="отказалась") as exc_info:
        generate_proposal(_client(), openai_client=openai_client, model="test-model")

    assert "Не могу помочь с этим запросом" in str(exc_info.value)
    assert _FAKE_API_KEY not in str(exc_info.value)


def test_generate_proposal_parsed_none_raises_generation_error() -> None:
    openai_client = _fake_openai(_completion(parsed=None, refusal=None))

    with pytest.raises(GenerationError, match="структурированное"):
        generate_proposal(_client(), openai_client=openai_client, model="test-model")


def _over_budget_proposal() -> ProposalContent:
    return _proposal(
        stages=[
            _stage(name="Этап 1", price=Decimal("200000")),
            _stage(name="Этап 2", price=Decimal("200000")),
            _stage(name="Этап 3", price=Decimal("200000")),
        ],
        total_cost=Decimal("600000"),
    )


def test_generate_proposal_retries_once_after_over_budget() -> None:
    client = _client()
    first = _over_budget_proposal()
    second = _proposal()
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = [
        _completion(parsed=first, content=first.model_dump_json()),
        _completion(parsed=second, content=second.model_dump_json()),
    ]

    result = generate_proposal(client, openai_client=openai_client, model="test-model")

    assert result == second
    assert openai_client.chat.completions.parse.call_count == 2
    retry_messages = openai_client.chat.completions.parse.call_args_list[1].kwargs["messages"]
    retry_text = str(retry_messages)
    assert retry_messages[-2]["role"] == "assistant"
    assert retry_messages[-1]["role"] == "user"
    assert "600000" in retry_text
    assert "500000" in retry_text


def test_generate_proposal_over_budget_twice_raises_generation_error() -> None:
    over_budget = _over_budget_proposal()
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = [
        _completion(parsed=over_budget, content=over_budget.model_dump_json()),
        _completion(parsed=over_budget, content=over_budget.model_dump_json()),
    ]

    with pytest.raises(GenerationError, match="600000") as exc_info:
        generate_proposal(_client(), openai_client=openai_client, model="test-model")

    assert openai_client.chat.completions.parse.call_count == 2
    assert "500000" in str(exc_info.value)
    assert _FAKE_API_KEY not in str(exc_info.value)


def test_generate_proposal_retries_when_total_differs_from_stages() -> None:
    mismatched = _proposal(total_cost=Decimal("250000"))
    valid = _proposal()
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = [
        _completion(parsed=mismatched, content=mismatched.model_dump_json()),
        _completion(parsed=valid, content=valid.model_dump_json()),
    ]

    result = generate_proposal(_client(), openai_client=openai_client, model="test-model")

    assert result == valid
    assert openai_client.chat.completions.parse.call_count == 2
    retry_text = str(openai_client.chat.completions.parse.call_args_list[1].kwargs["messages"])
    assert "250000" in retry_text
    assert "300000" in retry_text


@pytest.mark.parametrize(
    ("error", "match"),
    [
        (APIConnectionError(request=_http_request()), "подключиться"),
        (APITimeoutError(_http_request()), "время ожидания"),
        (
            AuthenticationError(
                f"invalid api key {_FAKE_API_KEY}",
                response=_http_response(401),
                body=None,
            ),
            "аутентификации",
        ),
        (
            RateLimitError(
                f"rate limited {_FAKE_API_KEY}",
                response=_http_response(429),
                body=None,
            ),
            "лимит",
        ),
        (
            APIStatusError(
                f"server error {_FAKE_API_KEY}",
                response=_http_response(500),
                body=None,
            ),
            "500",
        ),
        (LengthFinishReasonError(completion=MagicMock(usage=None)), "лимит длины"),
        (ContentFilterFinishReasonError(), "фильтром"),
        (
            ValidationError.from_exception_data("ProposalContent", []),
            "схеме",
        ),
    ],
)
def test_generate_proposal_maps_sdk_errors(error: Exception, match: str) -> None:
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = error

    with pytest.raises(GenerationError, match=match) as exc_info:
        generate_proposal(_client(), openai_client=openai_client, model="test-model")

    assert _FAKE_API_KEY not in str(exc_info.value)


def test_generate_proposal_includes_redacted_status_error_detail() -> None:
    leaked_token = "sk-leakedtoken99"
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = APIStatusError(
        f"model not found {leaked_token}",
        response=_http_response(400),
        body=None,
    )

    with pytest.raises(GenerationError) as exc_info:
        generate_proposal(_client(), openai_client=openai_client, model="test-model")

    message = str(exc_info.value)
    assert "400" in message
    assert "model not found" in message
    assert leaked_token not in message
    assert "sk-***" in message
    assert _FAKE_API_KEY not in message


def test_generate_proposal_auth_error_does_not_echo_server_text() -> None:
    openai_client = _fake_openai()
    openai_client.chat.completions.parse.side_effect = AuthenticationError(
        f"invalid api key {_FAKE_API_KEY}",
        response=_http_response(401),
        body=None,
    )

    with pytest.raises(GenerationError, match="аутентификации") as exc_info:
        generate_proposal(_client(), openai_client=openai_client, model="test-model")

    message = str(exc_info.value)
    assert "invalid api key" not in message
    assert _FAKE_API_KEY not in message
