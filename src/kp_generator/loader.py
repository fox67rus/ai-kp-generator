"""Load clients from CSV/XLSX files and parse budget values."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_SPACE_CHARS = (" ", "\u00a0", "\u202f", "\u2009")
_CURRENCY_RE = re.compile(r"(?i)(?:₽|рублей|рубля|руб\.?|rub)")
_THOUSANDS_RE = re.compile(r"(?i)(?:тыс\.?|млн\.?|миллион(?:а|ов)?)")
_RANGE_RE = re.compile(r"\d\s*[-–—]\s*\d")
_NUMBER_RE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")


def parse_budget(value: str) -> Decimal:
    """Parse a budget string into a positive Decimal amount.

    Accepts values such as ``500000``, ``500 000 ₽``, ``1 200 000,50`` and
    ``RUB 300000``. Raises ``ValueError`` for empty strings, non-numeric text,
    ranges, zero and negative amounts.
    """
    text = value.strip()
    if not text:
        raise ValueError("Бюджет не указан")

    if _THOUSANDS_RE.search(text):
        raise ValueError(f"Не удалось разобрать бюджет: {value!r}")
    if _RANGE_RE.search(text):
        raise ValueError(f"Не удалось разобрать бюджет: {value!r}")

    cleaned = text
    for char in _SPACE_CHARS:
        cleaned = cleaned.replace(char, "")
    cleaned = _CURRENCY_RE.sub("", cleaned).strip()
    if not cleaned or not _NUMBER_RE.fullmatch(cleaned):
        raise ValueError(f"Не удалось разобрать бюджет: {value!r}")

    try:
        amount = Decimal(cleaned.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"Не удалось разобрать бюджет: {value!r}") from exc

    if amount <= 0:
        raise ValueError("Бюджет должен быть больше нуля")
    return amount
