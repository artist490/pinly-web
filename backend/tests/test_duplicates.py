# Почти-дубликаты пинов по pHash: perception bytes, Хэмминг/схожесть,
# выборка из БД (видимость, лимит, порог) и интеграция с реальной схемой.

import io
import sqlite3

from PIL import Image, ImageDraw

from backend import duplicates
from backend.db import connection

from conftest import PNG, upload


def _hash_with_bits(bits: list[int]) -> str:
    """Hex-хэш из 64 бит: единицы в указанных позициях (0 — младший бит)."""
    value = 0
    for bit in bits:
        value |= 1 << bit
    return f"{value:016x}"


def _make_image(kind: str, size: tuple[int, int] = (128, 128)) -> Image.Image:
    """Картинки с крупными структурами: их pHash различается уверенно."""
    image = Image.new("RGB", size, (245, 245, 245))
    draw = ImageDraw.Draw(image)
    width, height = size
    if kind == "blocks":
        draw.rectangle([0, 0, int(width * 0.55), int(height * 0.75)], fill=(20, 20, 20))
        draw.ellipse([int(width * 0.5), int(height * 0.45), width - 1, height - 1], fill=(210, 40, 40))
    elif kind == "diag":
        draw.polygon([(0, height - 1), (width - 1, 0), (width - 1, height - 1)], fill=(30, 60, 160))
        draw.rectangle([0, 0, int(width * 0.4), int(height * 0.3)], fill=(240, 200, 20))
    elif kind == "cross":
        draw.rectangle([int(width * 0.4), 0, int(width * 0.6), height], fill=(10, 10, 10))
        draw.rectangle([0, int(height * 0.4), width, int(height * 0.6)], fill=(10, 10, 10))
    elif kind == "rings":
        for radius in range(int(width * 0.45), 5, -10):
            draw.ellipse(
                [width // 2 - radius, height // 2 - radius, width // 2 + radius, height // 2 + radius],
                fill=(30, 30, 30) if (radius // 10) % 2 else (250, 250, 250),
            )
    else:
        raise ValueError(kind)
    return image


def _image_bytes(image: Image.Image, fmt: str = "PNG", **save_kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **save_kwargs)
    return buffer.getvalue()


def _memory_db() -> sqlite3.Connection:
    """Минимальная таблица pins: только колонки, нужные поиску дублей."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        create table pins (
          id text primary key,
          title text not null default 'Без названия',
          phash text not null default '',
          status text not null default 'published',
          is_hidden integer
        );
        """
    )
    return conn


def _insert(
    conn: sqlite3.Connection,
    pin_id: str,
    phash: str,
    *,
    title: str = "",
    status: str = "published",
    is_hidden: int | None = 0,
) -> None:
    conn.execute(
        "insert into pins (id, title, phash, status, is_hidden) values (?, ?, ?, ?, ?)",
        (pin_id, title or pin_id, phash, status, is_hidden),
    )
    conn.commit()


# --- pHash по байтам -------------------------------------------------------


def test_perceptual_hash_bytes_stable_for_resized_and_recompressed():
    """Та же картинка после ресайза и JPEG-пережатия даёт близкий pHash."""
    original = _make_image("blocks")
    original_bytes = _image_bytes(original)
    base_hash = duplicates.perceptual_hash_bytes(original_bytes)
    assert len(base_hash) == 16
    assert all(ch in "0123456789abcdef" for ch in base_hash)

    same = duplicates.perceptual_hash_bytes(original_bytes)
    assert same == base_hash

    variants = {
        "resize_up": _image_bytes(original.resize((256, 256), Image.Resampling.LANCZOS)),
        "resize_down": _image_bytes(original.resize((48, 48), Image.Resampling.LANCZOS)),
        "jpeg_q60": _image_bytes(original, "JPEG", quality=60),
        "jpeg_q30": _image_bytes(original, "JPEG", quality=30),
    }
    for name, data in variants.items():
        variant_hash = duplicates.perceptual_hash_bytes(data)
        assert len(variant_hash) == 16, name
        distance = duplicates.hamming_distance(base_hash, variant_hash)
        assert distance <= 6, f"{name}: distance={distance}"
        assert duplicates.hash_similarity(base_hash, variant_hash) >= 0.9


def test_perceptual_hash_bytes_differs_for_other_images():
    """Разные сюжеты дают далёкие хэши."""
    blocks_hash = duplicates.perceptual_hash_bytes(_image_bytes(_make_image("blocks")))
    for kind in ("diag", "cross", "rings"):
        other_hash = duplicates.perceptual_hash_bytes(_image_bytes(_make_image(kind)))
        distance = duplicates.hamming_distance(blocks_hash, other_hash)
        assert distance > 12, f"{kind}: distance={distance}"
        assert duplicates.hash_similarity(blocks_hash, other_hash) < 0.8


def test_perceptual_hash_bytes_returns_empty_for_garbage():
    """Мусор, пустые данные и битый файл — пустая строка без исключения."""
    assert duplicates.perceptual_hash_bytes(b"") == ""
    assert duplicates.perceptual_hash_bytes(b"not an image at all") == ""
    # правильная сигнатура PNG, но дальше нечитаемый поток
    assert duplicates.perceptual_hash_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64) == ""
    # правильная сигнатура JPEG и обрыв — ни одного кадра не декодировать
    assert duplicates.perceptual_hash_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32) == ""
    assert duplicates.perceptual_hash_bytes(None) == ""  # noqa: PLC1702


# --- Расстояние и схожесть -------------------------------------------------


def test_hamming_distance_and_similarity_normal_values():
    zero = "0000000000000000"
    assert duplicates.hamming_distance(zero, zero) == 0
    assert duplicates.hash_similarity(zero, zero) == 1.0

    one = "0000000000000001"
    assert duplicates.hamming_distance(zero, one) == 1
    assert duplicates.hash_similarity(zero, one) == 0.984

    # регистр не важен
    assert duplicates.hamming_distance("ABCDEF0123456789", "abcdef0123456789") == 0

    assert duplicates.hamming_distance(zero, "ffffffffffffffff") == 64
    assert duplicates.hash_similarity(zero, "ffffffffffffffff") == 0.0

    near = _hash_with_bits([0, 1, 2])  # 0x7 — три единичных бита
    assert duplicates.hamming_distance(zero, near) == 3
    assert duplicates.hash_similarity(zero, near) == round(1 - 3 / 64, 3)


def test_hamming_distance_and_similarity_malformed_values():
    zero = "0000000000000000"
    bad_values = [
        "",
        "   ",
        "zzzzzzzzzzzzzzzz",
        "0000",
        "0123456789abcdef0",
        None,
        123,
    ]
    for bad in bad_values:
        assert duplicates.hamming_distance(zero, bad) == 64, repr(bad)
        assert duplicates.hamming_distance(bad, zero) == 64, repr(bad)
        assert duplicates.hash_similarity(zero, bad) == 0.0, repr(bad)
    # разные длины и оба битых
    assert duplicates.hamming_distance("0000", "00000000") == 64
    assert duplicates.hamming_distance("", "") == 64
    assert duplicates.hash_similarity("", "") == 0.0


# --- Поиск в БД ------------------------------------------------------------


def test_find_near_duplicates_filters_and_sorts():
    """Находит дубли, исключает себя, черновики, скрытые и пустые phash."""
    conn = _memory_db()
    base = _hash_with_bits([])  # 0000000000000000
    near1 = _hash_with_bits([0])  # distance 1
    near2 = _hash_with_bits([0, 1, 2])  # distance 3
    far = _hash_with_bits(list(range(20)))  # distance 20

    _insert(conn, "self", base, title="Сам")
    _insert(conn, "exact", base, title="Точный дубль")
    _insert(conn, "near1", near1, title="Почти 1")
    _insert(conn, "near2", near2, title="Почти 3")
    _insert(conn, "hidden_null", base, title="Без флага", is_hidden=None)
    _insert(conn, "far", far, title="Далеко")
    _insert(conn, "draft", base, title="Черновик", status="processing")
    _insert(conn, "hidden", base, title="Скрытый", is_hidden=1)
    _insert(conn, "empty", "", title="Без хэша")
    _insert(conn, "junk", "not-a-hash", title="Мусорный хэш")

    found = duplicates.find_near_duplicates(conn, base, exclude_id="self")
    ids = [item["id"] for item in found]
    assert ids == ["exact", "hidden_null", "near1", "near2"]

    by_id = {item["id"]: item for item in found}
    assert by_id["exact"] == {
        "id": "exact",
        "title": "Точный дубль",
        "similarity": 1.0,
        "distance": 0,
    }
    assert by_id["near1"]["distance"] == 1
    assert by_id["near1"]["similarity"] == 0.984
    assert by_id["near2"]["distance"] == 3
    assert by_id["near2"]["title"] == "Почти 3"

    # без exclude_id собственный пин тоже попадает в выдачу
    with_self = [item["id"] for item in duplicates.find_near_duplicates(conn, base)]
    assert "self" in with_self

    # порог: только точные совпадения
    strict = duplicates.find_near_duplicates(conn, base, exclude_id="self", max_distance=0)
    assert [item["id"] for item in strict] == ["exact", "hidden_null"]

    # лимит
    limited = duplicates.find_near_duplicates(conn, base, exclude_id="self", limit=1)
    assert [item["id"] for item in limited] == ["exact"]
    assert duplicates.find_near_duplicates(conn, base, exclude_id="self", limit=0) == []

    # пустой и битый вход
    assert duplicates.find_near_duplicates(conn, "") == []
    assert duplicates.find_near_duplicates(conn, "nonsense") == []
    conn.close()


def test_find_near_duplicates_supports_sqlite_row_factory():
    """Соединение с row_factory=sqlite3.Row (как в db.connection) тоже работает."""
    conn = _memory_db()
    conn.row_factory = sqlite3.Row
    hash_value = _hash_with_bits([])
    _insert(conn, "a", hash_value, title="Первый")
    _insert(conn, "b", hash_value, title="Второй")
    found = duplicates.find_near_duplicates(conn, hash_value, exclude_id="a")
    assert [item["id"] for item in found] == ["b"]
    assert found[0]["title"] == "Второй"
    conn.close()


def test_find_duplicates_for_pin_reads_pin_hash_and_handles_empty():
    conn = _memory_db()
    base = _hash_with_bits([])
    near = _hash_with_bits([0, 1])
    _insert(conn, "origin", base, title="Исходный")
    _insert(conn, "copy", near, title="Копия")
    _insert(conn, "blank", "", title="Пустой")

    found = duplicates.find_duplicates_for_pin(conn, "origin")
    assert [item["id"] for item in found] == ["copy"]
    assert found[0]["distance"] == 2
    assert found[0]["title"] == "Копия"
    # себя среди дублей нет
    assert all(item["id"] != "origin" for item in found)

    assert duplicates.find_duplicates_for_pin(conn, "blank") == []
    assert duplicates.find_duplicates_for_pin(conn, "missing") == []

    best = duplicates.best_match(conn, base, exclude_id="origin")
    assert best is not None and best["id"] == "copy"
    assert duplicates.best_match(conn, base, exclude_id="origin", max_distance=1) is None
    conn.close()


# --- Реальная схема через приложение --------------------------------------


def test_find_duplicates_for_pin_real_schema(client, user):
    """Проверка на настоящей таблице pins (после миграций) через connection()."""
    first = upload(user, content=PNG, title="Первый").json()["pin"]["id"]
    second = upload(user, content=PNG, title="Второй").json()["pin"]["id"]
    first_hash = "0123456789abcdef"
    second_hash = "0123456789abcdee"  # отличается одним битом

    with connection() as conn:
        conn.execute(
            "update pins set phash = ?, status = 'published', is_hidden = 0 where id = ?",
            (first_hash, first),
        )
        conn.execute(
            "update pins set phash = ?, status = 'published', is_hidden = 0 where id = ?",
            (second_hash, second),
        )

        found = duplicates.find_duplicates_for_pin(conn, first)
        by_id = {item["id"]: item for item in found}
        assert second in by_id
        assert first not in by_id
        assert by_id[second]["title"] == "Второй"
        assert by_id[second]["distance"] == 1
        assert by_id[second]["similarity"] == 0.984

        # скрытый пин перестаёт находиться
        conn.execute("update pins set is_hidden = 1 where id = ?", (second,))
        hidden_found = duplicates.find_duplicates_for_pin(conn, first)
        assert second not in [item["id"] for item in hidden_found]

        # и пустой phash у исходного пина даёт пустой список
        conn.execute("update pins set phash = '' where id = ?", (first,))
        assert duplicates.find_duplicates_for_pin(conn, first) == []
