from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader
from reportlab.lib import fonts as rl_fonts
from reportlab.pdfbase import pdfmetrics

from kp_generator.ai_generator import dry_run_proposal
from kp_generator.loader import load_clients
from kp_generator.models import Client, ProposalContent, WorkStage
from kp_generator.pdf_builder import (
    FONT_BOLD,
    FONT_REGULAR,
    PdfBuildError,
    build_pdf,
    format_money,
    register_fonts,
)

_FONTS_DIR = Path(__file__).resolve().parents[1] / "fonts"
_SAMPLE_CSV = Path(__file__).resolve().parents[1] / "data" / "sample_clients.csv"
_ON_DATE = date(2026, 12, 19)


def _client(**overrides: object) -> Client:
    data: dict[str, object] = {
        "company_name": "ООО Тест",
        "contact_person": "Иван Петров",
        "needs": "Автоматизация обработки заявок",
        "budget": Decimal("500000"),
    }
    data.update(overrides)
    return Client.model_validate(data)


def _proposal(client: Client | None = None, **overrides: object) -> ProposalContent:
    source = client or _client()
    proposal = dry_run_proposal(source)
    if not overrides:
        return proposal
    payload = proposal.model_dump()
    payload.update(overrides)
    return ProposalContent.model_validate(payload)


def _extract_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _page_font_names(page: object) -> list[str]:
    resources = page.get("/Resources")  # type: ignore[union-attr]
    if resources is None:
        return []
    resources = resources.get_object()
    fonts = resources.get("/Font")
    if fonts is None:
        return []
    fonts = fonts.get_object()
    names: list[str] = []
    for key in fonts:
        font = fonts[key].get_object()
        base = font.get("/BaseFont")
        if base is not None:
            names.append(str(base))
        descendants = font.get("/DescendantFonts")
        if descendants is None:
            continue
        for descendant in descendants:
            descendant_font = descendant.get_object()
            descendant_base = descendant_font.get("/BaseFont")
            if descendant_base is not None:
                names.append(str(descendant_base))
    return names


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


def test_build_pdf_creates_non_empty_pdf(tmp_path: Path) -> None:
    client = _client()
    proposal = _proposal(client)
    output_path = tmp_path / "proposal.pdf"

    result = build_pdf(
        client,
        proposal,
        output_path,
        fonts_dir=_FONTS_DIR,
        on_date=_ON_DATE,
    )

    assert result == output_path
    data = output_path.read_bytes()
    assert data.startswith(b"%PDF")
    assert len(data) > 0


def test_build_pdf_extracted_text_contains_cyrillic_and_footer(tmp_path: Path) -> None:
    loaded = load_clients(_SAMPLE_CSV)
    client = loaded.clients[0]
    proposal = dry_run_proposal(client)
    output_path = tmp_path / "sample.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    text = _extract_text(output_path)
    assert client.company_name in text
    assert client.contact_person in text
    assert "Итого" in text
    assert format_money(proposal.total_cost) in text
    assert "Страница 1" in text
    assert "19.12.2026" in text
    assert "Сформировано 19.12.2026" in text


def test_build_pdf_embeds_dejavu_fonts(tmp_path: Path) -> None:
    client = _client()
    proposal = _proposal(client)
    output_path = tmp_path / "fonts.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    reader = PdfReader(str(output_path))
    font_names = [name for page in reader.pages for name in _page_font_names(page)]
    assert font_names
    assert any("DejaVu" in name for name in font_names)


def test_build_pdf_escapes_special_characters(tmp_path: Path) -> None:
    client = _client(
        company_name='Рога & Копыта <МСК> "Центр"',
        contact_person='Анна "И" <Тест>',
        needs='Интеграция A & B <важно> и "срочно"',
    )
    proposal = _proposal(client)
    output_path = tmp_path / "special.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    text = _extract_text(output_path)
    assert "Рога & Копыта <МСК>" in text
    assert '"Центр"' in text
    assert "A & B" in text
    assert "<важно>" in text
    assert '"срочно"' in text


def test_build_pdf_long_text_is_multipage_with_footer_on_each_page(tmp_path: Path) -> None:
    long_needs = ("Очень длинное описание потребности клиента. " * 80).strip()
    long_description = ("Подробное описание этапа работ с деталями внедрения. " * 40).strip()
    client = _client(needs=long_needs)
    base = dry_run_proposal(client)
    stages = [
        WorkStage(
            name=stage.name,
            description=long_description,
            duration=stage.duration,
            price=stage.price,
        )
        for stage in base.stages
    ]
    proposal = _proposal(
        client,
        problem_summary=long_needs,
        solution=long_needs,
        greeting=long_needs,
        stages=stages,
        benefits=[long_needs, long_description],
        call_to_action=long_needs,
    )
    output_path = tmp_path / "long.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    reader = PdfReader(str(output_path))
    assert len(reader.pages) >= 2
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        assert f"Страница {index}" in text
        assert "Сформировано 19.12.2026" in text


def _typical_four_stage_proposal() -> tuple[Client, ProposalContent]:
    """Return a realistic 4-stage proposal with 2–3 line descriptions and 4 benefits."""
    client = _client(
        company_name='ООО "ТехноСтрой"',
        contact_person="Мария Ковалева",
        needs="Автоматизация обработки заявок и интеграция с 1С",
        budget=Decimal("500000"),
    )
    proposal = ProposalContent(
        title=(
            "Коммерческое предложение для ООО «ТехноСтрой»: "
            "автоматизация обработки заявок и интеграция с 1С"
        ),
        greeting="Мария, добрый день!",
        problem_summary=(
            "ООО «ТехноСтрой» необходимо автоматизировать обработку заявок "
            "и настроить обмен данными между системой заявок и 1С."
        ),
        solution=(
            "Предлагаем настроить единый процесс обработки заявок: от регистрации "
            "и назначения ответственного до закрытия. На первом этапе согласуем, "
            "какие данные и в каком направлении передаются между системой заявок и 1С."
        ),
        stages=[
            WorkStage(
                name="Обследование и согласование требований",
                description=(
                    "Уточним порядок обработки заявок, согласуем статусы, "
                    "правила назначения ответственных и состав данных для обмена с 1С."
                ),
                duration="1 неделя",
                price=Decimal("50000"),
            ),
            WorkStage(
                name="Настройка обработки заявок",
                description=(
                    "Настроим карточку заявки, маршруты обработки, "
                    "правила назначения ответственных и уведомления об изменениях статуса."
                ),
                duration="2 недели",
                price=Decimal("150000"),
            ),
            WorkStage(
                name="Интеграция с 1С",
                description=(
                    "Настроим обмен согласованными данными с 1С, проверим передачу "
                    "на тестовых заявках и журнал ошибок обмена."
                ),
                duration="3 недели",
                price=Decimal("200000"),
            ),
            WorkStage(
                name="Приёмка и запуск",
                description=(
                    "Совместно проверим обработку заявок и обмен с 1С, "
                    "устраним замечания и передадим инструкцию пользователям."
                ),
                duration="1 неделя",
                price=Decimal("80000"),
            ),
        ],
        total_cost=Decimal("480000"),
        benefits=[
            "По каждой заявке видны её статус и ответственный.",
            "Согласованные данные передаются в 1С без повторного ручного ввода.",
            "Ошибки обмена можно отслеживать в журнале.",
            "Сотрудники получают понятную инструкцию по работе с заявками.",
        ],
        call_to_action=(
            "Мария, предложите удобное время для короткой встречи, "
            "чтобы согласовать объём работ и дату старта."
        ),
    )
    return client, proposal


def test_build_pdf_typical_proposal_fits_one_page(tmp_path: Path) -> None:
    client, proposal = _typical_four_stage_proposal()
    output_path = tmp_path / "typical.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    reader = PdfReader(str(output_path))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text() or ""
    assert "Выгоды" in text
    assert "Следующий шаг" in text
    assert "Страница 1" in text


def test_build_pdf_long_proposal_keeps_closing_sections(tmp_path: Path) -> None:
    long_needs = ("Очень длинное описание потребности клиента. " * 80).strip()
    long_description = ("Подробное описание этапа работ с деталями внедрения. " * 40).strip()
    client = _client(needs=long_needs)
    proposal = ProposalContent(
        title="Коммерческое предложение для ООО Тест",
        greeting=long_needs,
        problem_summary=long_needs,
        solution=long_needs,
        stages=[
            WorkStage(
                name=f"Этап {index}",
                description=long_description,
                duration="1 неделя",
                price=Decimal("100000"),
            )
            for index in range(1, 5)
        ],
        total_cost=Decimal("400000"),
        benefits=[long_needs, long_description, "Понятные сроки.", "Прозрачный план работ."],
        call_to_action=long_needs,
    )
    output_path = tmp_path / "long-closing.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    reader = PdfReader(str(output_path))
    assert len(reader.pages) > 1
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    last_page = reader.pages[-1].extract_text() or ""
    assert "Выгоды" in full_text
    assert "Следующий шаг" in full_text
    assert "Следующий шаг" in last_page


def test_build_pdf_creates_parent_directories(tmp_path: Path) -> None:
    client = _client()
    proposal = _proposal(client)
    output_path = tmp_path / "nested" / "company" / "proposal.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    assert output_path.is_file()
    assert output_path.stat().st_size > 0


def test_build_pdf_missing_fonts_raises(tmp_path: Path) -> None:
    client = _client()
    proposal = _proposal(client)
    missing_dir = tmp_path / "missing-fonts"

    with pytest.raises(PdfBuildError, match="DejaVuSans.ttf") as exc_info:
        build_pdf(
            client,
            proposal,
            tmp_path / "out.pdf",
            fonts_dir=missing_dir,
            on_date=_ON_DATE,
        )

    assert str(missing_dir / "DejaVuSans.ttf") in str(exc_info.value)


def test_build_pdf_sets_metadata(tmp_path: Path) -> None:
    client = _client()
    proposal = _proposal(client)
    output_path = tmp_path / "meta.pdf"

    build_pdf(client, proposal, output_path, fonts_dir=_FONTS_DIR, on_date=_ON_DATE)

    reader = PdfReader(str(output_path))
    assert reader.metadata is not None
    assert reader.metadata.title == proposal.title
    assert reader.metadata.author == "ai-kp-generator"
