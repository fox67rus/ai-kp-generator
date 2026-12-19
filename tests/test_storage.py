from datetime import date
from pathlib import Path

import pytest

from kp_generator.loader import load_clients
from kp_generator.storage import build_output_path, sanitize_name

_ON_DATE = date(2026, 12, 19)

_FORBIDDEN_IN_RESULT = '<>:"/\\|?*«»“”„'


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('ООО "ТехноСтрой"', "ООО_ТехноСтрой"),
        ("ООО «ТехноСтрой»", "ООО_ТехноСтрой"),
        ("ИП Сидоров / Автоматика", "ИП_Сидоров_Автоматика"),
        ("  АО  Северный  Контур.  ", "АО_Северный_Контур"),
        ("<>:?*", "company"),
        ("con", "con_"),
        ("CON", "CON_"),
        ("nul", "nul_"),
        ("COM1", "COM1_"),
        ("LPT9", "LPT9_"),
        ("CON.txt", "CON_.txt"),
        ("ООО\x00Тест\nПлюс", "ОООТест_Плюс"),
        ("a\tb\nc", "a_b_c"),
        ("ООО Ромашка\nМосква", "ООО_Ромашка_Москва"),
        ("a\rb\r\nc", "a_b_c"),
        ("ООО\u00a0Ромашка", "ООО_Ромашка"),
        ("a\x07b", "ab"),
        ("Keep-Me.And&Plus+(OK)", "Keep-Me.And&Plus+(OK)"),
    ],
)
def test_sanitize_name_examples(raw: str, expected: str) -> None:
    assert sanitize_name(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        'ООО "ТехноСтрой"',
        "ИП Сидоров / Автоматика",
        "  АО  Северный  Контур.  ",
        "<>:?*",
        "con",
        "CON.txt",
        "a\tb\nc",
        "ООО Ромашка\nМосква",
        "A" * 120,
        "___",
        "",
    ],
)
def test_sanitize_name_is_idempotent(raw: str) -> None:
    once = sanitize_name(raw)
    assert sanitize_name(once) == once


def test_sanitize_name_truncates_long_names() -> None:
    raw = ("Север_" * 30) + ".."

    result = sanitize_name(raw)

    assert len(result) <= 80
    assert not result.endswith(("_", "."))
    assert result


def test_sample_clients_sanitize_to_safe_non_empty_names() -> None:
    loaded = load_clients(Path("data/sample_clients.csv"))

    assert loaded.clients
    for client in loaded.clients:
        safe = sanitize_name(client.company_name)
        assert safe
        assert all(char not in _FORBIDDEN_IN_RESULT for char in safe)
        assert all(ord(char) >= 32 for char in safe)


def test_build_output_path_creates_folder_and_uses_date(tmp_path: Path) -> None:
    output_dir = tmp_path / "output"

    path = build_output_path(output_dir, 'ООО "ТехноСтрой"', _ON_DATE)

    assert path == output_dir / "ООО_ТехноСтрой" / "KP_ООО_ТехноСтрой_2026-12-19.pdf"
    assert path.parent.is_dir()
    assert not path.exists()
    assert path.resolve().is_relative_to(output_dir.resolve())


def test_build_output_path_adds_numeric_suffix_when_files_exist(tmp_path: Path) -> None:
    output_dir = tmp_path / "output"
    first = build_output_path(output_dir, "АО Северный Контур", _ON_DATE)
    first.write_bytes(b"")

    second = build_output_path(output_dir, "АО Северный Контур", _ON_DATE)
    second.write_bytes(b"")
    third = build_output_path(output_dir, "АО Северный Контур", _ON_DATE)

    assert first.name == "KP_АО_Северный_Контур_2026-12-19.pdf"
    assert second.name == "KP_АО_Северный_Контур_2026-12-19_2.pdf"
    assert third.name == "KP_АО_Северный_Контур_2026-12-19_3.pdf"
    assert first.exists()
    assert second.exists()
    assert not third.exists()


def test_build_output_path_uses_different_folders_for_different_companies(
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "output"

    first = build_output_path(output_dir, 'ООО "ТехноСтрой"', _ON_DATE)
    second = build_output_path(output_dir, "ИП Сидоров / Автоматика", _ON_DATE)

    assert first.parent != second.parent
    assert first.parent.name == "ООО_ТехноСтрой"
    assert second.parent.name == "ИП_Сидоров_Автоматика"
    assert first.resolve().is_relative_to(output_dir.resolve())
    assert second.resolve().is_relative_to(output_dir.resolve())
