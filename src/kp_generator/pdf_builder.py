"""Build commercial proposal PDF documents with ReportLab."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from kp_generator.models import Client, ProposalContent

FONT_REGULAR = "DejaVuSans"
FONT_BOLD = "DejaVuSans-Bold"
ACCENT_COLOR = colors.HexColor("#1B4F72")
_FONT_FILES = (
    (FONT_REGULAR, "DejaVuSans.ttf"),
    (FONT_BOLD, "DejaVuSans-Bold.ttf"),
)
_MONEY_QUANTUM = Decimal("0.01")
# DejaVu Sans 2.37 includes U+20BD RUBLE SIGN in both regular and bold faces.
_CURRENCY_SIGN = "₽"
_PAGE_MARGIN = 18 * mm
_FOOTER_BOTTOM = 10 * mm
_BOTTOM_MARGIN = 22 * mm
_ZEBRA_COLOR = colors.HexColor("#F4F7FA")
_CTA_BACKGROUND = colors.HexColor("#EAF1F8")
_GRID_COLOR = colors.HexColor("#D0D7DE")
_MUTED_COLOR = colors.HexColor("#4A5560")
_TOTAL_BACKGROUND = colors.HexColor("#E8EEF4")
_PDF_AUTHOR = "ai-kp-generator"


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


def escape_paragraph(text: str) -> str:
    """Escape text for ReportLab Paragraph markup and keep line breaks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return escape(normalized).replace("\n", "<br/>")


def build_pdf(
    client: Client,
    proposal: ProposalContent,
    output_path: Path,
    *,
    fonts_dir: Path,
    on_date: date,
) -> Path:
    """Render a commercial proposal PDF and return ``output_path``.

    Creates missing parent directories. User and model text is XML-escaped
    before it is placed into Paragraph flowables.
    """
    register_fonts(fonts_dir)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    styles = _build_styles()
    document = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=_PAGE_MARGIN,
        rightMargin=_PAGE_MARGIN,
        topMargin=_PAGE_MARGIN,
        bottomMargin=_BOTTOM_MARGIN,
        title=proposal.title,
        author=_PDF_AUTHOR,
    )
    story = _build_story(client, proposal, on_date, styles, document.width)

    def _draw_page(canvas: Canvas, _doc: SimpleDocTemplate) -> None:
        _draw_footer(canvas, on_date)

    document.build(story, onFirstPage=_draw_page, onLaterPages=_draw_page)
    return output_path


def _build_styles() -> dict[str, ParagraphStyle]:
    """Create paragraph styles that use the registered DejaVu family."""
    return {
        "kicker": ParagraphStyle(
            "Kicker",
            fontName=FONT_BOLD,
            fontSize=9,
            leading=12,
            textColor=ACCENT_COLOR,
            spaceAfter=2,
        ),
        "title": ParagraphStyle(
            "ProposalTitle",
            fontName=FONT_BOLD,
            fontSize=16,
            leading=20,
            textColor=colors.HexColor("#1A1A1A"),
            spaceAfter=4,
        ),
        "date": ParagraphStyle(
            "ProposalDate",
            fontName=FONT_REGULAR,
            fontSize=9,
            leading=12,
            textColor=_MUTED_COLOR,
            spaceAfter=6,
        ),
        "heading": ParagraphStyle(
            "SectionHeading",
            fontName=FONT_BOLD,
            fontSize=12,
            leading=16,
            textColor=ACCENT_COLOR,
            spaceBefore=10,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "Body",
            fontName=FONT_REGULAR,
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#1A1A1A"),
            alignment=TA_LEFT,
        ),
        "label": ParagraphStyle(
            "ClientLabel",
            fontName=FONT_BOLD,
            fontSize=9,
            leading=12,
            textColor=_MUTED_COLOR,
        ),
        "value": ParagraphStyle(
            "ClientValue",
            fontName=FONT_REGULAR,
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#1A1A1A"),
        ),
        "th": ParagraphStyle(
            "TableHeader",
            fontName=FONT_BOLD,
            fontSize=9,
            leading=12,
            textColor=colors.white,
        ),
        "th_right": ParagraphStyle(
            "TableHeaderRight",
            fontName=FONT_BOLD,
            fontSize=9,
            leading=12,
            textColor=colors.white,
            alignment=TA_RIGHT,
        ),
        "td": ParagraphStyle(
            "TableCell",
            fontName=FONT_REGULAR,
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#1A1A1A"),
        ),
        "td_right": ParagraphStyle(
            "TableCellRight",
            fontName=FONT_REGULAR,
            fontSize=9,
            leading=12,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#1A1A1A"),
        ),
        "td_bold_right": ParagraphStyle(
            "TableCellBoldRight",
            fontName=FONT_BOLD,
            fontSize=9,
            leading=12,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#1A1A1A"),
        ),
        "cta": ParagraphStyle(
            "CallToAction",
            fontName=FONT_REGULAR,
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#1A1A1A"),
        ),
    }


def _build_story(
    client: Client,
    proposal: ProposalContent,
    on_date: date,
    styles: dict[str, ParagraphStyle],
    content_width: float,
) -> list[object]:
    """Assemble Platypus flowables for one commercial proposal."""
    date_label = on_date.strftime("%d.%m.%Y")
    story: list[object] = [
        Paragraph("Коммерческое предложение", styles["kicker"]),
        Paragraph(escape_paragraph(proposal.title), styles["title"]),
        Paragraph(date_label, styles["date"]),
        HRFlowable(
            width="100%",
            thickness=1.5,
            color=ACCENT_COLOR,
            spaceBefore=0,
            spaceAfter=10,
        ),
        _client_table(client, styles, content_width),
        Spacer(1, 8),
        Paragraph(escape_paragraph(proposal.greeting), styles["body"]),
        Paragraph("Задача", styles["heading"]),
        Paragraph(escape_paragraph(proposal.problem_summary), styles["body"]),
        Paragraph("Решение", styles["heading"]),
        Paragraph(escape_paragraph(proposal.solution), styles["body"]),
        Paragraph("Этапы работ", styles["heading"]),
        _stages_table(proposal, styles, content_width),
        Paragraph("Выгоды", styles["heading"]),
        ListFlowable(
            [Paragraph(escape_paragraph(item), styles["body"]) for item in proposal.benefits],
            bulletType="bullet",
            start="•",
            leftIndent=14,
            bulletFontName=FONT_REGULAR,
            bulletFontSize=10,
            spaceBefore=0,
            spaceAfter=4,
        ),
        Paragraph("Следующий шаг", styles["heading"]),
        _cta_box(proposal.call_to_action, styles, content_width),
    ]
    return story


def _client_table(
    client: Client,
    styles: dict[str, ParagraphStyle],
    content_width: float,
) -> Table:
    """Build the two-column client details table."""
    label_width = 42 * mm
    rows = [
        [
            Paragraph("Компания", styles["label"]),
            Paragraph(escape_paragraph(client.company_name), styles["value"]),
        ],
        [
            Paragraph("Контактное лицо", styles["label"]),
            Paragraph(escape_paragraph(client.contact_person), styles["value"]),
        ],
        [
            Paragraph("Бюджет клиента", styles["label"]),
            Paragraph(escape_paragraph(format_money(client.budget)), styles["value"]),
        ],
    ]
    table = Table(rows, colWidths=[label_width, content_width - label_width])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_REGULAR),
                ("BACKGROUND", (0, 0), (-1, -1), _ZEBRA_COLOR),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LINEBELOW", (0, 0), (-1, -2), 0.3, _GRID_COLOR),
                ("BOX", (0, 0), (-1, -1), 0.4, _GRID_COLOR),
            ]
        )
    )
    return table


def _stages_table(
    proposal: ProposalContent,
    styles: dict[str, ParagraphStyle],
    content_width: float,
) -> Table:
    """Build the stages and cost table with a repeating header and total row."""
    number_width = 12 * mm
    duration_width = 28 * mm
    price_width = 32 * mm
    stage_width = content_width - number_width - duration_width - price_width

    header = [
        Paragraph("№", styles["th"]),
        Paragraph("Этап", styles["th"]),
        Paragraph("Срок", styles["th"]),
        Paragraph("Стоимость", styles["th_right"]),
    ]
    rows: list[list[Paragraph]] = [header]
    for index, stage in enumerate(proposal.stages, start=1):
        stage_text = (
            f"<b>{escape_paragraph(stage.name)}</b><br/>{escape_paragraph(stage.description)}"
        )
        rows.append(
            [
                Paragraph(str(index), styles["td"]),
                Paragraph(stage_text, styles["td"]),
                Paragraph(escape_paragraph(stage.duration), styles["td"]),
                Paragraph(escape_paragraph(format_money(stage.price)), styles["td_right"]),
            ]
        )
    rows.append(
        [
            Paragraph("", styles["td"]),
            Paragraph("<b>Итого</b>", styles["td"]),
            Paragraph("", styles["td"]),
            Paragraph(
                f"<b>{escape_paragraph(format_money(proposal.total_cost))}</b>",
                styles["td_bold_right"],
            ),
        ]
    )

    table = Table(
        rows,
        colWidths=[number_width, stage_width, duration_width, price_width],
        repeatRows=1,
    )
    last_data_row = len(rows) - 2
    style_commands: list[tuple[object, ...]] = [
        ("FONTNAME", (0, 0), (-1, -1), FONT_REGULAR),
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT_COLOR),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (3, 1), (3, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("GRID", (0, 0), (-1, -1), 0.3, _GRID_COLOR),
        ("BACKGROUND", (0, -1), (-1, -1), _TOTAL_BACKGROUND),
        ("FONTNAME", (0, -1), (-1, -1), FONT_BOLD),
    ]
    for row_index in range(1, last_data_row + 1):
        if row_index % 2 == 0:
            style_commands.append(("BACKGROUND", (0, row_index), (-1, row_index), _ZEBRA_COLOR))
    table.setStyle(TableStyle(style_commands))
    return table


def _cta_box(
    call_to_action: str,
    styles: dict[str, ParagraphStyle],
    content_width: float,
) -> Table:
    """Wrap the call to action in a lightly shaded box."""
    table = Table(
        [[Paragraph(escape_paragraph(call_to_action), styles["cta"])]],
        colWidths=[content_width],
    )
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_REGULAR),
                ("BACKGROUND", (0, 0), (-1, -1), _CTA_BACKGROUND),
                ("BOX", (0, 0), (-1, -1), 0.6, ACCENT_COLOR),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def _draw_footer(canvas: Canvas, on_date: date) -> None:
    """Draw the date on the left and the page number on the right."""
    canvas.saveState()
    canvas.setFont(FONT_REGULAR, 8)
    canvas.setFillColor(_MUTED_COLOR)
    page_width, _page_height = A4
    date_label = on_date.strftime("%d.%m.%Y")
    canvas.drawString(_PAGE_MARGIN, _FOOTER_BOTTOM, f"Сформировано {date_label}")
    canvas.drawRightString(
        page_width - _PAGE_MARGIN,
        _FOOTER_BOTTOM,
        f"Страница {canvas.getPageNumber()}",
    )
    canvas.restoreState()
