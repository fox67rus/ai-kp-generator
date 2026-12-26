from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from kp_generator.loader import LoaderError, load_clients, parse_budget

_EN_HEADERS = "company_name,contact_person,needs,budget"
_RU_HEADERS = "Название компании;Контактное лицо;Потребности клиента;Бюджет"
_VALID_EN_ROW = "ООО Север,Анна Смирнова,Автоматизация заявок,500000"
_VALID_RU_ROW = 'ООО "ТехноСтрой";Мария Ковалева;Интеграция с 1С;500 000 ₽'


def _write_csv(path: Path, content: str, encoding: str = "utf-8") -> Path:
    path.write_text(content, encoding=encoding)
    return path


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
        ("500.000", Decimal("500000")),
        ("500,000", Decimal("500000")),
        ("1.200.000", Decimal("1200000")),
        ("1,200,000", Decimal("1200000")),
        ("1.200.000,50", Decimal("1200000.50")),
        ("1,200,000.50", Decimal("1200000.50")),
        ("1200000.5", Decimal("1200000.5")),
        ("750000.50", Decimal("750000.50")),
        ("750000.5", Decimal("750000.5")),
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
        "1,20,000",
        "500.0000",
        "1.200,000.5",
    ],
)
def test_parse_budget_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_budget(raw)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
@pytest.mark.parametrize(
    ("headers", "row", "delimiter"),
    [
        (_EN_HEADERS, _VALID_EN_ROW, ","),
        (_RU_HEADERS, _VALID_RU_ROW, ";"),
    ],
)
def test_load_csv_utf8_and_delimiters(
    tmp_path: Path, encoding: str, headers: str, row: str, delimiter: str
) -> None:
    path = _write_csv(tmp_path / "clients.csv", f"{headers}\n{row}\n", encoding=encoding)

    result = load_clients(path)

    assert len(result.errors) == 0
    assert len(result.clients) == 1
    assert result.clients[0].budget == Decimal("500000")
    assert result.clients[0].row_number == 2
    if delimiter == ";":
        assert result.clients[0].company_name == 'ООО "ТехноСтрой"'
    else:
        assert result.clients[0].company_name == "ООО Север"


def test_load_xlsx(tmp_path: Path) -> None:
    path = tmp_path / "clients.xlsx"
    pd.DataFrame(
        [
            {
                "company_name": "ООО Север",
                "contact_person": "Анна Смирнова",
                "needs": "Автоматизация заявок",
                "budget": "350000",
            }
        ]
    ).to_excel(path, index=False)

    result = load_clients(path)

    assert len(result.errors) == 0
    assert len(result.clients) == 1
    assert result.clients[0].company_name == "ООО Север"
    assert result.clients[0].budget == Decimal("350000")


def test_load_mixed_case_headers_with_extra_spaces(tmp_path: Path) -> None:
    headers = "  Company_Name , Contact-Person , NEEDS , Budget "
    path = _write_csv(
        tmp_path / "clients.csv",
        f"{headers}\n{_VALID_EN_ROW}\n",
    )

    result = load_clients(path)

    assert len(result.clients) == 1
    assert result.clients[0].contact_person == "Анна Смирнова"


def test_extra_columns_are_ignored(tmp_path: Path) -> None:
    path = _write_csv(
        tmp_path / "clients.csv",
        "company_name,contact_person,needs,budget,comment\n"
        "ООО Север,Анна Смирнова,Автоматизация заявок,500000,лишнее\n",
    )

    result = load_clients(path)

    assert len(result.clients) == 1
    assert result.clients[0].needs == "Автоматизация заявок"


def test_empty_rows_are_skipped(tmp_path: Path) -> None:
    path = _write_csv(
        tmp_path / "clients.csv",
        f"{_EN_HEADERS}\n{_VALID_EN_ROW}\n,,,\nООО Восток,Игорь Белов,Поддержка портала,200000\n",
    )

    result = load_clients(path)

    assert [client.company_name for client in result.clients] == ["ООО Север", "ООО Восток"]
    assert [client.row_number for client in result.clients] == [2, 4]
    assert result.errors == []


def test_invalid_row_is_reported_and_valid_rows_still_load(tmp_path: Path) -> None:
    path = _write_csv(
        tmp_path / "clients.csv",
        f"{_EN_HEADERS}\n"
        f"{_VALID_EN_ROW}\n"
        "ООО Брак,,Автоматизация,договорной\n"
        "ООО Восток,Игорь Белов,Поддержка портала,200000\n",
    )

    result = load_clients(path)

    assert [client.company_name for client in result.clients] == ["ООО Север", "ООО Восток"]
    assert len(result.errors) == 1
    assert result.errors[0].row_number == 3
    assert "Строка 3" in result.errors[0].message
    assert "контактное лицо" in result.errors[0].message
    assert "бюджет" in result.errors[0].message.lower()


def test_missing_required_column_raises_loader_error(tmp_path: Path) -> None:
    path = _write_csv(
        tmp_path / "clients.csv",
        "company_name,contact_person,needs\nООО Север,Анна Смирнова,Автоматизация заявок\n",
    )

    with pytest.raises(LoaderError, match="Не хватает обязательных колонок: Бюджет \\(budget\\)"):
        load_clients(path)


def test_unsupported_extension_raises_loader_error(tmp_path: Path) -> None:
    path = tmp_path / "clients.txt"
    path.write_text("not a table", encoding="utf-8")

    with pytest.raises(LoaderError, match="Неподдерживаемый формат файла"):
        load_clients(path)


def test_missing_file_raises_loader_error(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="Файл не найден"):
        load_clients(tmp_path / "absent.csv")


def test_non_utf8_csv_raises_loader_error(tmp_path: Path) -> None:
    path = tmp_path / "clients.csv"
    path.write_bytes(
        "Название компании;Контактное лицо;Потребности клиента;Бюджет\n"
        "ООО Север;Анна Смирнова;Автоматизация заявок;500000\n".encode("cp1251")
    )

    with pytest.raises(LoaderError, match="UTF-8") as exc_info:
        load_clients(path)

    message = str(exc_info.value)
    assert "CSV UTF-8" in message
    assert ".xlsx" in message


def test_xlsx_extension_is_case_insensitive(tmp_path: Path) -> None:
    path = tmp_path / "clients.XLSX"
    pd.DataFrame(
        [
            {
                "Компания": "ИП Сидоров / Автоматика",
                "Контакт": "Павел Сидоров",
                "Потребности": "Разработка кабинета дилера",
                "Бюджет": "1 200 000 руб.",
            }
        ]
    ).to_excel(path, index=False)

    result = load_clients(path)

    assert len(result.clients) == 1
    assert result.clients[0].company_name == "ИП Сидоров / Автоматика"
    assert result.clients[0].budget == Decimal("1200000")


def test_sample_clients_csv_loads_five_valid_clients() -> None:
    path = Path(__file__).resolve().parents[1] / "data" / "sample_clients.csv"

    result = load_clients(path)

    assert len(result.clients) == 5
    assert result.errors == []
    names = [client.company_name for client in result.clients]
    assert any('"' in name for name in names)
    assert any("/" in name for name in names)
    assert all(client.budget > 0 for client in result.clients)


def test_sample_clients_xlsx_matches_csv() -> None:
    data_dir = Path(__file__).resolve().parents[1] / "data"
    csv_result = load_clients(data_dir / "sample_clients.csv")
    xlsx_result = load_clients(data_dir / "sample_clients.xlsx")

    assert len(xlsx_result.clients) == 5
    assert xlsx_result.errors == []
    assert [client.company_name for client in xlsx_result.clients] == [
        client.company_name for client in csv_result.clients
    ]
    assert [client.budget for client in xlsx_result.clients] == [
        client.budget for client in csv_result.clients
    ]
