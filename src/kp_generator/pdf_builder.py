"""Build commercial proposal PDF documents with ReportLab."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT_REGULAR = "DejaVuSans"
FONT_BOLD = "DejaVuSans-Bold"
_FONT_FILES = (
    (FONT_REGULAR, "DejaVuSans.ttf"),
    (FONT_BOLD, "DejaVuSans-Bold.ttf"),
)
_MONEY_QUANTUM = Decimal("0.01")
# DejaVu Sans 2.37 includes U+20BD RUBLE SIGN in both regular and bold faces.
_CURRENCY_SIGN = "₽"


class PdfBuildError(Exception):
    """Raised when a commercial proposal PDF cannot be built."""


def register_fonts(fonts_dir: Path) -> None:
    """Register DejaVu Sans fonts and a family so Paragraph ``<b>`` works.

    Safe to call more than once: already registered faces are left unchanged.
    Missing TTF files raise ``PdfBuildError`` with the expected path.
    """
    fonts_dir = Path(fonts_dir)
    resolved: dict[str, Path] = {}
    for font_name, filename in _FONT_FILES:
        font_path = fonts_dir / filename
        if not font_path.is_file():
            raise PdfBuildError(f"Не найден файл шрифта: {font_path}")
        resolved[font_name] = font_path

    registered = set(pdfmetrics.getRegisteredFontNames())
    for font_name, _filename in _FONT_FILES:
        if font_name not in registered:
            pdfmetrics.registerFont(TTFont(font_name, str(resolved[font_name])))

    pdfmetrics.registerFontFamily(
        FONT_REGULAR,
        normal=FONT_REGULAR,
        bold=FONT_BOLD,
        italic=FONT_REGULAR,
        boldItalic=FONT_BOLD,
    )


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
