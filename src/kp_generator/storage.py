"""Sanitize company names and build proposal output paths."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

_FORBIDDEN_CHARS = frozenset('<>:"/\\|?*«»“”„')
_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }
)
_MAX_NAME_LENGTH = 80
_FALLBACK_NAME = "company"
_SPACE_RE = re.compile(r"\s+")
_UNDERSCORE_RE = re.compile(r"_+")


def sanitize_name(name: str) -> str:
    """Return a Windows-safe folder or file stem for a company name.

    Whitespace, including line breaks from Excel cells, becomes underscores.
    Other control characters, forbidden punctuation and typographic quotes
    are removed. Reserved device names get a trailing underscore, and the
    result is truncated to 80 characters.
    """
    normalized = "".join(" " if char.isspace() else char for char in name)
    cleaned = "".join(char for char in normalized if _is_allowed_char(char))
    cleaned = _SPACE_RE.sub(" ", cleaned).strip()
    cleaned = cleaned.replace(" ", "_")
    cleaned = _UNDERSCORE_RE.sub("_", cleaned)
    cleaned = cleaned.strip("_. ")
    cleaned = cleaned[:_MAX_NAME_LENGTH].rstrip("_.")
    cleaned = _escape_reserved_name(cleaned)
    return cleaned or _FALLBACK_NAME


def build_output_path(output_dir: Path, company_name: str, on_date: date) -> Path:
    """Return a unique PDF path inside a per-company folder.

    The company folder is created with ``mkdir(parents=True, exist_ok=True)``.
    The PDF file itself is not created here (``pdf_builder`` writes it later);
    uniqueness is checked by existence at call time, so an existing file is
    never overwritten: ``_2``, ``_3``, ... are appended instead.
    """
    safe_name = sanitize_name(company_name)
    company_dir = Path(output_dir) / safe_name
    company_dir.mkdir(parents=True, exist_ok=True)

    date_stamp = on_date.isoformat()
    candidate = company_dir / f"KP_{safe_name}_{date_stamp}.pdf"
    suffix = 2
    while candidate.exists():
        candidate = company_dir / f"KP_{safe_name}_{date_stamp}_{suffix}.pdf"
        suffix += 1
    return candidate


def _is_allowed_char(char: str) -> bool:
    """Return True when the character may stay in a sanitized name."""
    return ord(char) >= 32 and char not in _FORBIDDEN_CHARS


def _escape_reserved_name(name: str) -> str:
    """Append '_' when the stem is a Windows reserved device name."""
    if not name:
        return name
    stem = name.split(".", 1)[0]
    if stem.upper() in _RESERVED_NAMES:
        return f"{stem}_{name[len(stem) :]}"
    return name
