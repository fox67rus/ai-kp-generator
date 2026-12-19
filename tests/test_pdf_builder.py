from decimal import Decimal
from pathlib import Path

import pytest
from reportlab.lib import fonts as rl_fonts
from reportlab.pdfbase import pdfmetrics

from kp_generator.pdf_builder import (
    FONT_BOLD,
    FONT_REGULAR,
    PdfBuildError,
    format_money,
    register_fonts,
)

_FONTS_DIR = Path(__file__).resolve().parents[1] / "fonts"


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("500000"), "500 000 ₽"),
        (Decimal("1200000.50"), "1 200 000,50 ₽"),
        (Decimal("0"), "0 ₽"),
        (Decimal("999"), "999 ₽"),
        (Decimal("1200000.5"), "1 200 000,50 ₽"),
        (Decimal("1000.00"), "1 000 ₽"),
    ],
)
def test_format_money_cases(amount: Decimal, expected: str) -> None:
    assert format_money(amount) == expected


def test_register_fonts_registers_family() -> None:
    register_fonts(_FONTS_DIR)

    registered = set(pdfmetrics.getRegisteredFontNames())
    assert FONT_REGULAR in registered
    assert FONT_BOLD in registered
    assert rl_fonts.tt2ps(FONT_REGULAR, 0, 0) == FONT_REGULAR
    assert rl_fonts.tt2ps(FONT_REGULAR, 1, 0) == FONT_BOLD


def test_register_fonts_is_idempotent() -> None:
    register_fonts(_FONTS_DIR)
    register_fonts(_FONTS_DIR)

    registered = pdfmetrics.getRegisteredFontNames()
    assert registered.count(FONT_REGULAR) == 1
    assert registered.count(FONT_BOLD) == 1


def test_register_fonts_missing_dir_raises(tmp_path: Path) -> None:
    missing_dir = tmp_path / "no-fonts"

    with pytest.raises(PdfBuildError, match="DejaVuSans.ttf") as exc_info:
        register_fonts(missing_dir)

    assert str(missing_dir / "DejaVuSans.ttf") in str(exc_info.value)
