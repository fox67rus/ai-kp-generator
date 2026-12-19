"""Load clients from CSV/XLSX files and parse budget values."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from pandas.errors import EmptyDataError, ParserError
from pydantic import ValidationError

from kp_generator.models import Client

_SPACE_CHARS = (" ", "\u00a0", "\u202f", "\u2009")
_CURRENCY_RE = re.compile(r"(?i)(?:₽|рублей|рубля|руб\.?|rub)")
_THOUSANDS_RE = re.compile(r"(?i)(?:тыс\.?|млн\.?|миллион(?:а|ов)?)")
_RANGE_RE = re.compile(r"\d\s*[-–—]\s*\d")
_HEADER_SPACE_RE = re.compile(r"\s+")
_UTF8_CSV_ERROR = (
    "Файл должен быть в кодировке UTF-8: {path}. "
    "Пересохраните его как CSV UTF-8 или используйте .xlsx."
)

_REQUIRED_FIELDS = ("company_name", "contact_person", "needs", "budget")
_FIELD_LABELS = {
    "company_name": "Название компании (company_name)",
    "contact_person": "Контактное лицо (contact_person)",
    "needs": "Потребности клиента (needs)",
    "budget": "Бюджет (budget)",
}
_HEADER_ALIASES = {
    "company name": "company_name",
    "company": "company_name",
    "название компании": "company_name",
    "компания": "company_name",
    "contact person": "contact_person",
    "contact": "contact_person",
    "контактное лицо": "contact_person",
    "контакт": "contact_person",
    "needs": "needs",
    "потребности клиента": "needs",
    "потребности": "needs",
    "budget": "budget",
    "бюджет": "budget",
}
_EMPTY_FIELD_MESSAGES = {
    "company_name": "не указано название компании",
    "contact_person": "не указано контактное лицо",
    "needs": "не указаны потребности клиента",
    "budget": "не указан бюджет",
}


class LoaderError(Exception):
    """Raised when a client file cannot be loaded."""


@dataclass(frozen=True)
class RowError:
    """A single invalid data row that was skipped."""

    row_number: int
    message: str


@dataclass(frozen=True)
class LoadResult:
    """Valid clients and per-row errors collected while loading a file."""

    clients: list[Client]
    errors: list[RowError]


def parse_budget(value: str) -> Decimal:
    """Parse a budget string into a positive Decimal amount.

    Accepts values such as ``500000``, ``500 000 ₽``, ``1 200 000,50``,
    ``500.000`` and ``RUB 300000``. Raises ``ValueError`` for empty strings,
    non-numeric text, ranges, ambiguous separators, zero and negative amounts.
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
    try:
        normalized = _normalize_budget_number(cleaned)
        amount = Decimal(normalized)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Не удалось разобрать бюджет: {value!r}") from exc

    if amount <= 0:
        raise ValueError("Бюджет должен быть больше нуля")
    return amount


def _normalize_budget_number(cleaned: str) -> str:
    """Convert a cleaned budget token into a Decimal-compatible string."""
    if not cleaned:
        raise ValueError("empty budget number")

    sign = ""
    body = cleaned
    if body[0] in "+-":
        sign = body[0]
        body = body[1:]
    if not body or any(char not in "0123456789.," for char in body):
        raise ValueError("malformed budget number")

    has_dot = "." in body
    has_comma = "," in body
    if has_dot and has_comma:
        return sign + _normalize_mixed_separators(body)
    if has_dot or has_comma:
        separator = "." if has_dot else ","
        return sign + _normalize_single_separator(body, separator)
    if not body.isdigit():
        raise ValueError("malformed budget number")
    return sign + body


def _normalize_mixed_separators(body: str) -> str:
    """Parse a number that uses one separator for thousands and the other for decimals."""
    last_dot = body.rfind(".")
    last_comma = body.rfind(",")
    if last_dot > last_comma:
        decimal_sep, thousands_sep = ".", ","
    else:
        decimal_sep, thousands_sep = ",", "."

    whole, fraction = body.rsplit(decimal_sep, 1)
    if decimal_sep in whole or not fraction.isdigit() or not 1 <= len(fraction) <= 2:
        raise ValueError("malformed budget number")
    digits = _digits_from_thousands(whole, thousands_sep)
    return f"{digits}.{fraction}"


def _normalize_single_separator(body: str, separator: str) -> str:
    """Parse a number that uses only '.' or only ','."""
    parts = body.split(separator)
    if any(not part.isdigit() for part in parts):
        raise ValueError("malformed budget number")

    if len(parts) == 2:
        whole, fraction = parts
        if 1 <= len(fraction) <= 2:
            return f"{whole}.{fraction}"
        if len(fraction) == 3 and 1 <= len(whole) <= 3:
            return whole + fraction
        raise ValueError("ambiguous or malformed budget number")

    if not _is_thousands_groups(parts):
        raise ValueError("malformed budget number")
    return "".join(parts)


def _digits_from_thousands(whole: str, separator: str) -> str:
    """Strip a thousands separator after validating group sizes."""
    if separator not in whole:
        if not whole.isdigit():
            raise ValueError("malformed budget number")
        return whole
    parts = whole.split(separator)
    if not _is_thousands_groups(parts):
        raise ValueError("malformed budget number")
    return "".join(parts)


def _is_thousands_groups(parts: list[str]) -> bool:
    """Return True when parts form 1-3 digits followed by groups of exactly 3."""
    if len(parts) < 2 or any(not part.isdigit() for part in parts):
        return False
    if not 1 <= len(parts[0]) <= 3:
        return False
    return all(len(part) == 3 for part in parts[1:])


def load_clients(path: Path) -> LoadResult:
    """Load and validate clients from a CSV or XLSX file."""
    file_path = Path(path)
    if not file_path.is_file():
        raise LoaderError(f"Файл не найден: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        frame = _read_csv(file_path)
    elif suffix == ".xlsx":
        frame = _read_xlsx(file_path)
    else:
        shown = file_path.suffix or "(нет расширения)"
        raise LoaderError(f"Неподдерживаемый формат файла: {shown}")

    column_map = _map_headers(list(frame.columns))
    clients: list[Client] = []
    errors: list[RowError] = []

    for offset, record in enumerate(frame.to_dict(orient="records"), start=2):
        values = {
            field: _cell_str(record.get(source_column, ""))
            for field, source_column in column_map.items()
        }
        if all(not values[field] for field in _REQUIRED_FIELDS):
            continue
        try:
            clients.append(_client_from_row(values, offset))
        except ValueError as exc:
            errors.append(RowError(row_number=offset, message=str(exc)))

    return LoadResult(clients=clients, errors=errors)


def _read_csv(path: Path) -> pd.DataFrame:
    """Read a CSV file as strings, detecting UTF-8 BOM and the delimiter."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LoaderError(_UTF8_CSV_ERROR.format(path=path)) from exc
    except OSError as exc:
        raise LoaderError(f"Не удалось прочитать файл: {path}") from exc

    if not text.strip():
        raise LoaderError(f"Файл пуст: {path}")

    delimiter = _detect_delimiter(text.splitlines()[0])
    try:
        frame = pd.read_csv(
            path,
            encoding="utf-8-sig",
            sep=delimiter,
            dtype=str,
            keep_default_na=False,
            skip_blank_lines=False,
        )
    except EmptyDataError as exc:
        raise LoaderError(f"Файл пуст: {path}") from exc
    except UnicodeDecodeError as exc:
        raise LoaderError(_UTF8_CSV_ERROR.format(path=path)) from exc
    except (ParserError, OSError, ValueError) as exc:
        raise LoaderError(f"Не удалось прочитать файл: {path}") from exc

    if frame.columns.empty:
        raise LoaderError(f"Файл пуст: {path}")
    return frame


def _read_xlsx(path: Path) -> pd.DataFrame:
    """Read the first sheet of an XLSX file as strings."""
    try:
        frame = pd.read_excel(
            path,
            engine="openpyxl",
            dtype=str,
            keep_default_na=False,
        )
    except EmptyDataError as exc:
        raise LoaderError(f"Файл пуст: {path}") from exc
    except (OSError, ValueError, ImportError) as exc:
        raise LoaderError(f"Не удалось прочитать файл: {path}") from exc

    if frame.columns.empty:
        raise LoaderError(f"Файл пуст: {path}")
    return frame


def _detect_delimiter(header_line: str) -> str:
    """Choose ',' or ';' from the CSV header line."""
    try:
        dialect = csv.Sniffer().sniff(header_line, delimiters=",;")
        if dialect.delimiter in {",", ";"}:
            return dialect.delimiter
    except csv.Error:
        pass
    if header_line.count(";") > header_line.count(","):
        return ";"
    return ","


def _normalize_header(name: object) -> str:
    """Normalize a column header for alias lookup."""
    text = str(name).strip().lower().replace("ё", "е")
    text = text.replace("_", " ").replace("-", " ")
    return _HEADER_SPACE_RE.sub(" ", text)


def _map_headers(columns: list[object]) -> dict[str, object]:
    """Map source column names to required client fields."""
    mapped: dict[str, object] = {}
    for column in columns:
        field = _HEADER_ALIASES.get(_normalize_header(column))
        if field is None or field in mapped:
            continue
        mapped[field] = column

    missing = [field for field in _REQUIRED_FIELDS if field not in mapped]
    if missing:
        labels = ", ".join(_FIELD_LABELS[field] for field in missing)
        raise LoaderError(f"Не хватает обязательных колонок: {labels}")
    return mapped


def _cell_str(value: object) -> str:
    """Convert a table cell to a stripped string."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.lower() == "nan":
        return ""
    return text


def _client_from_row(values: dict[str, str], row_number: int) -> Client:
    """Validate one data row into a Client or raise ValueError."""
    problems: list[str] = []
    for field in ("company_name", "contact_person", "needs"):
        if not values[field]:
            problems.append(_EMPTY_FIELD_MESSAGES[field])

    budget: Decimal | None = None
    if not values["budget"]:
        problems.append(_EMPTY_FIELD_MESSAGES["budget"])
    else:
        try:
            budget = parse_budget(values["budget"])
        except ValueError as exc:
            problems.append(f"бюджет: {exc}")

    if problems:
        raise ValueError(f"Строка {row_number}: {'; '.join(problems)}")

    try:
        return Client(
            company_name=values["company_name"],
            contact_person=values["contact_person"],
            needs=values["needs"],
            budget=budget,
            row_number=row_number,
        )
    except ValidationError as exc:
        details = "; ".join(error["msg"] for error in exc.errors())
        raise ValueError(f"Строка {row_number}: {details}") from exc
