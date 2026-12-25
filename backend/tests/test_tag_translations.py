# -*- coding: utf-8 -*-
"""Тесты курированного русско-английского словаря тегов RAM++ (backend/tag_translations.py).

Проверяем целостность словаря относительно ram_tag_list.txt и поведение функций
localize_tag / localize_tags. Внешние модели и сеть не нужны.
"""

from pathlib import Path

from backend.tag_translations import MAPPING, localize_tag, localize_tags

RAM_TAG_LIST = Path(__file__).resolve().parents[1] / "models" / "ram-plus" / "ram_tag_list.txt"


def _ram_tags() -> set[str]:
    return {line.strip() for line in RAM_TAG_LIST.read_text(encoding="utf-8").splitlines() if line.strip()}


def test_mapping_size_at_least_250():
    assert len(MAPPING) >= 250


def test_mapping_keys_exist_in_ram_tag_list():
    ram_tags = _ram_tags()
    missing = [key for key in MAPPING if key not in ram_tags]
    assert missing == [], f"Ключи отсутствуют в ram_tag_list.txt: {missing[:20]}"


def test_mapping_values_are_nonempty_cyrillic():
    for key, value in MAPPING.items():
        assert isinstance(value, str) and value.strip(), f"Пустой перевод для {key!r}"
        assert value == value.strip(), f"Перевод {key!r} содержит пробелы по краям"
        assert value == value.lower(), f"Перевод {key!r} не в нижнем регистре: {value!r}"
        assert any("а" <= ch <= "я" or ch == "ё" for ch in value.lower()), (
            f"Перевод {key!r} не содержит кириллицы: {value!r}"
        )


def test_localize_tag_known_and_case_insensitive():
    assert localize_tag("coffee") == "кофе"
    assert localize_tag("Coffee") == "кофе"
    assert localize_tag("  TABLE  ") == "стол"
    assert localize_tag("sky") == "небо"


def test_localize_tag_unknown_and_empty():
    assert localize_tag("some unknown tag") == "some unknown tag"
    assert localize_tag("  xyzzy  ") == "xyzzy"
    assert localize_tag("") == ""
    assert localize_tag("   ") == ""


def test_localize_tags_preserves_order_and_dedupes():
    assert localize_tags(["sky", "  ", "coffee", "Table", "coffee", "COFFEE"]) == [
        "небо",
        "кофе",
        "стол",
    ]
    assert localize_tags([]) == []


def test_localize_tags_unknown_tags_keep_case_and_dedupe_case_insensitively():
    assert localize_tags(["Zzz", "zzz", "unknown tag"]) == ["Zzz", "unknown tag"]
