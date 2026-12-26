"""Format ruble amounts for human-readable text."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_MONEY_QUANTUM = Decimal("0.01")
# DejaVu Sans 2.37 includes U+20BD RUBLE SIGN in both regular and bold faces.
_CURRENCY_SIGN = "₽"


def format_money(amount: Decimal) -> str:
    """Format a ruble amount as ``500 000 ₽`` or ``1 200 000,50 ₽``.

    Whole amounts omit the fractional part. Other values use two decimal
    places with a comma. Thousands are grouped with a regular space.
    """
    quantized = Decimal(amount).quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    sign = "-" if quantized < 0 else ""
    absolute = abs(quantized)
    whole = int(absolute)
    grouped = f"{whole:,}".replace(",", " ")
    cents = int((absolute - Decimal(whole)) * 100)
    if cents == 0:
        return f"{sign}{grouped} {_CURRENCY_SIGN}"
    return f"{sign}{grouped},{cents:02d} {_CURRENCY_SIGN}"
