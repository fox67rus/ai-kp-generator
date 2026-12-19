from decimal import Decimal

import pytest

from kp_generator.loader import parse_budget


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("500000", Decimal("500000")),
        ("500 000", Decimal("500000")),
        ("500\u00a0000", Decimal("500000")),
        ("500\u202f000", Decimal("500000")),
        ("500 000 ₽", Decimal("500000")),
        ("500 000 руб.", Decimal("500000")),
        ("500000 рублей", Decimal("500000")),
        ("1 200 000,50", Decimal("1200000.50")),
        ("1200000.50", Decimal("1200000.50")),
        ("RUB 300000", Decimal("300000")),
        ("  350000  ", Decimal("350000")),
    ],
)
def test_parse_budget_accepts_common_formats(raw: str, expected: Decimal) -> None:
    assert parse_budget(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "договорной",
        "300-500 тыс",
        "300-500",
        "500 тыс",
        "1.2 млн",
        "0",
        "0,00",
        "-100",
        "-500 000 ₽",
    ],
)
def test_parse_budget_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_budget(raw)
