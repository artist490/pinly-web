# -*- coding: utf-8 -*-
"""Почти-дубликаты пинов по перцептивному хэшу (pHash).

Самодостаточный модуль без новых зависимостей: хэш считается уже знакомым
pagereader.perceptual_hash (Pillow + numpy), сравнение — по расстоянию
Хэмминга между 64-битными hex-строками. Поиск идёт по опубликованным и
нескрытым пинам с непустым phash; для небольших объёмов витрины полный
проход по phash дешевле, чем отдельная индексная структура.
"""

from __future__ import annotations

import io
import sqlite3
import string

from PIL import Image, UnidentifiedImageError

from .pagereader import perceptual_hash

HASH_BITS = 64
_HEX_DIGITS = set(string.hexdigits)


def _normalize_hash(value: object) -> str:
    """Привести hex-хэш к нижнему регистру; мусор превращается в пустую строку."""
    if not isinstance(value, str):
        return ""
    text = value.strip().lower()
    if len(text) != HASH_BITS // 4:
        return ""
    if any(ch not in _HEX_DIGITS for ch in text):
        return ""
    return text


def perceptual_hash_bytes(data: bytes) -> str:
    """Посчитать pHash по байтам картинки.

    Пустая строка — данных нет, файл не картинка или повреждён.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)) or not data:
        return ""
    try:
        with Image.open(io.BytesIO(bytes(data))) as image:
            return perceptual_hash(image)
    except (UnidentifiedImageError, OSError, ValueError, TypeError):
        return ""
    except Exception:
        # perceptual_hash уже ловит ошибки декодирования, но подстрахуемся:
        # функция не должна ронять обработку пина из-за странного файла.
        return ""


def hamming_distance(a: str, b: str) -> int:
    """Расстояние Хэмминга между двумя 64-битными hex-хэшами.

    Некорректные, пустые или разной длины значения не бросают исключение —
    возвращается HASH_BITS (64), то есть «максимально далеки».
    """
    left = _normalize_hash(a)
    right = _normalize_hash(b)
    if not left or not right:
        return HASH_BITS
    return bin(int(left, 16) ^ int(right, 16)).count("1")


def hash_similarity(a: str, b: str) -> float:
    """Схожесть в долях единицы: 1 - distance/64, округление до 3 знаков."""
    distance = hamming_distance(a, b)
    if distance >= HASH_BITS:
        return 0.0
    value = 1.0 - distance / HASH_BITS
    return round(max(0.0, min(1.0, value)), 3)


def _field(row, name: str, index: int):
    """Достать поле строки и для sqlite3.Row, и для обычного кортежа."""
    if isinstance(row, sqlite3.Row):
        return row[name]
    if isinstance(row, dict):
        return row.get(name)
    return row[index]


def find_near_duplicates(
    conn: sqlite3.Connection,
    phash: str,
    exclude_id: str = "",
    limit: int = 5,
    max_distance: int = 12,
) -> list[dict]:
    """Найти опубликованные нескрытые пины, близкие к phash.

    Возвращает список словарей {"id", "title", "similarity", "distance"},
    отсортированный по возрастанию расстояния. Пустой или некорректный phash —
    пустой список.
    """
    target = _normalize_hash(phash)
    if not target or not isinstance(limit, int) or limit <= 0:
        return []
    rows = conn.execute(
        "select id, title, phash from pins "
        "where status = 'published' "
        "and (is_hidden = 0 or is_hidden is null) "
        "and phash <> '' "
        "and id <> ?",
        (exclude_id or "",),
    ).fetchall()
    matches: list[dict] = []
    for row in rows:
        candidate_hash = _normalize_hash(_field(row, "phash", 2))
        if not candidate_hash:
            continue
        distance = hamming_distance(target, candidate_hash)
        if distance > max_distance:
            continue
        matches.append(
            {
                "id": _field(row, "id", 0),
                "title": _field(row, "title", 1) or "",
                "similarity": hash_similarity(target, candidate_hash),
                "distance": distance,
            }
        )
    # При равном расстоянии порядок детерминированный — по идентификатору.
    matches.sort(key=lambda item: (item["distance"], str(item["id"])))
    return matches[:limit]


def find_duplicates_for_pin(
    conn: sqlite3.Connection,
    pin_id: str,
    limit: int = 5,
    max_distance: int = 12,
) -> list[dict]:
    """Почти-дубликаты для уже сохранённого пина (сам пин исключается)."""
    row = conn.execute(
        "select phash from pins where id = ?", (pin_id,)
    ).fetchone()
    if row is None:
        return []
    phash = _field(row, "phash", 0)
    if not _normalize_hash(phash):
        return []
    return find_near_duplicates(
        conn,
        phash,
        exclude_id=pin_id,
        limit=limit,
        max_distance=max_distance,
    )


def best_match(
    conn: sqlite3.Connection,
    phash: str,
    exclude_id: str = "",
    max_distance: int = 12,
) -> dict | None:
    """Самый близкий дубль или None, если в пределах порога никого нет."""
    found = find_near_duplicates(
        conn,
        phash,
        exclude_id=exclude_id,
        limit=1,
        max_distance=max_distance,
    )
    return found[0] if found else None
