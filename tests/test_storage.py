from pathlib import Path

import pytest

from kp_generator.loader import load_clients
from kp_generator.storage import sanitize_name

_FORBIDDEN_IN_RESULT = '<>:"/\\|?*«»“”„'


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('ООО "ТехноСтрой"', "ООО_ТехноСтрой"),
        ("ООО «ТехноСтрой»", "ООО_ТехноСтрой"),
        ("ИП Сидоров / Автоматика", "ИП_Сидоров_Автоматика"),
        ("  АО  Северный  Контур.  ", "АО_Северный_Контур"),
        ("<>:?*", "company"),
        ("con", "con_"),
        ("CON", "CON_"),
        ("nul", "nul_"),
        ("COM1", "COM1_"),
        ("LPT9", "LPT9_"),
        ("CON.txt", "CON_.txt"),
        ("ООО\x00Тест\nПлюс", "ОООТестПлюс"),
        ("Keep-Me.And&Plus+(OK)", "Keep-Me.And&Plus+(OK)"),
    ],
)
def test_sanitize_name_examples(raw: str, expected: str) -> None:
    assert sanitize_name(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        'ООО "ТехноСтрой"',
        "ИП Сидоров / Автоматика",
        "  АО  Северный  Контур.  ",
        "<>:?*",
        "con",
        "CON.txt",
        "A" * 120,
        "___",
        "",
    ],
)
def test_sanitize_name_is_idempotent(raw: str) -> None:
    once = sanitize_name(raw)
    assert sanitize_name(once) == once


def test_sanitize_name_truncates_long_names() -> None:
    raw = ("Север_" * 30) + ".."

    result = sanitize_name(raw)

    assert len(result) <= 80
    assert not result.endswith(("_", "."))
    assert result


def test_sample_clients_sanitize_to_safe_non_empty_names() -> None:
    loaded = load_clients(Path("data/sample_clients.csv"))

    assert loaded.clients
    for client in loaded.clients:
        safe = sanitize_name(client.company_name)
        assert safe
        assert all(char not in _FORBIDDEN_IN_RESULT for char in safe)
        assert all(ord(char) >= 32 for char in safe)
