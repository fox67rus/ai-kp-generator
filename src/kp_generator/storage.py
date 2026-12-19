"""Sanitize company names and build proposal output paths."""

from __future__ import annotations

import re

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

    Forbidden punctuation, control characters and typographic quotes are
    removed, whitespace becomes underscores, reserved device names get a
    trailing underscore, and the result is truncated to 80 characters.
    """
    cleaned = "".join(char for char in name if _is_allowed_char(char))
    cleaned = _SPACE_RE.sub(" ", cleaned).strip()
    cleaned = cleaned.replace(" ", "_")
    cleaned = _UNDERSCORE_RE.sub("_", cleaned)
    cleaned = cleaned.strip("_. ")
    cleaned = cleaned[:_MAX_NAME_LENGTH].rstrip("_.")
    cleaned = _escape_reserved_name(cleaned)
    return cleaned or _FALLBACK_NAME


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
