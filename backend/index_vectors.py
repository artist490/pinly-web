# -*- coding: utf-8 -*-
"""Индексация пинов локальными векторами прямо из базы — без сайта и сети.

    python -m backend.index_vectors            # текстовые векторы
    python -m backend.index_vectors --images    # плюс векторы картинок
    python -m backend.index_vectors --reset     # пересобрать всё заново

Зачем отдельно от `npm run index`: тот ходит в работающий сайт за лентой и
качает картинки по HTTP — это единственный путь для внешних пинов (ov-…, wc-…)
с чужих хостингов. Локальные загрузки лежат у нас на диске, и незачем ради них
поднимать Next: берём строки из SQLite, считаем ruCLIP и пишем .cache/vectors.json.

Оба пути пишут одно хранилище (backend/embeddings.py, store), поэтому
смешивать их безопасно: формат записи включает model и dim.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import embeddings, pins
from .db import connection

TEXT_LIMIT = 0  # 0 — без ограничения
PER_SAVE = 25  # как часто сбрасывать индекс на диск

# Сид для переноса между машинами: в git кладём только пины с внешними URL —
# их картинки доступны в любом клоне, локальные загрузки там были бы битыми.
SEED_PATH = Path(__file__).resolve().parent.parent / "shared" / "vectors.seed.json"


def write_seed() -> int:
    """Сохранить переносимую часть индекса в shared/vectors.seed.json."""
    store = embeddings.store
    items = [
        it
        for it in store.items
        if str(it["pin"].get("sourceUrl") or "").startswith(("http://", "https://"))
    ]
    SEED_PATH.parent.mkdir(parents=True, exist_ok=True)
    SEED_PATH.write_text(
        json.dumps(
            {
                "version": embeddings.STORE_VERSION,
                "model": embeddings.embed_model(),
                "dim": embeddings.embed_dimensions(),
                "means": store.means,
                "items": items,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"сид: {len(items)} внешних пинов -> {SEED_PATH}")
    return len(items)


TAG_LIMIT = 5


def pin_text(pin: dict) -> str:
    """Текст пина для эмбеддинга: заголовок, теги, категория, потом описание.

    Порядок не случайный: контекст ruCLIP — 77 токенов, и всё после обрезки
    модель не видит. Заголовок и теги дают больше смысла, чем описание, а
    описание ценно только когда оно короткое — режем до 120 символов.
    """
    parts = [pin.get("title") or "", *[str(t) for t in (pin.get("tags") or [])][:TAG_LIMIT]]
    description = (pin.get("description") or "").strip()
    if description:
        parts.append(description[:120])
    parts.append(pin.get("category") or "")
    return ". ".join(part for part in parts if part)


def _rows(limit: int) -> list:
    with connection() as conn:
        return conn.execute(
            "select * from pins order by created_at desc" + (" limit ?" if limit else ""),
            (limit,) if limit else (),
        ).fetchall()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="локальные векторы пинов (ruCLIP)")
    parser.add_argument("--images", action="store_true", help="считать ещё и векторы картинок")
    parser.add_argument("--text-only", action="store_true", help="только текст")
    parser.add_argument("--limit", type=int, default=0, help="сколько пинов взять (по умолчанию все)")
    parser.add_argument("--reset", action="store_true", help="начать с пустого индекса")
    parser.add_argument(
        "--seed",
        action="store_true",
        help="после индексации обновить shared/vectors.seed.json (только внешние пины)",
    )
    args = parser.parse_args(argv)

    if not embeddings.embeddings_enabled():
        print(
            "нет весов локальной модели: python -m backend.local_embed.weights",
            file=sys.stderr,
        )
        return 1

    store = embeddings.store
    if args.reset:
        # --reset — полная пересборка с нуля: средние считаем заново по
        # сырым векторам (центрированные восстановить до сырых нельзя)
        store.items = []
        store.means = {}
    else:
        store.load()
    print(
        f"модель {embeddings.embed_model()} (dim {embeddings.embed_dimensions()}), "
        f"в индексе уже {len(store.items)} векторов"
    )

    rows = _rows(args.limit)
    if not rows:
        print("в базе нет пинов — нечего индексировать")
        return 0
    with connection() as conn:
        cards = pins.cards(conn, rows)
    print(f"пинов: {len(cards)}")

    with_images = args.images and not args.text_only
    started = time.perf_counter()
    dirty = 0
    image_count = 0
    text_done = 0

    # Считаем через embeddings.embed_texts/embed_image, а не напрямую в
    # onnxruntime: тогда работает общий кэш батчей, и повторный запуск
    # не пересчитывает то же самое.
    import asyncio

    async def run() -> None:
        nonlocal dirty, image_count, text_done
        for index, pin in enumerate(cards, start=1):
            text = pin_text(pin)
            vectors = await embeddings.embed_texts([text])
            if vectors and vectors[0]:
                store.upsert(pin, vectors[0], "text")
                dirty += 1
                text_done += 1
            if with_images:
                data = embeddings.pin_image_bytes(pin)
                if data:
                    try:
                        vector = await embeddings.embed_image(data)
                    except Exception as exc:  # noqa: BLE001 — битый файл не повод падать
                        print(f"\nпропущен {pin['id']}: {exc}")
                        vector = None
                    if vector:
                        store.upsert(pin, vector, "image")
                        dirty += 1
                        image_count += 1
            if dirty >= PER_SAVE:
                store.save()
                dirty = 0
            elapsed = time.perf_counter() - started
            print(
                f"\r{index}/{len(cards)} пинов, текст {text_done}, картинок {image_count}, "
                f"{elapsed:.0f} с",
                end="",
                flush=True,
            )

    asyncio.run(run())
    # Центрирование — последним шагом: пока индекс неполный, среднее «плавает».
    embeddings.add_centering(store)
    store.save()
    total = time.perf_counter() - started
    print(
        f"\nготово: {len(store.items)} векторов "
        f"(текст {store.count('text')}, картинки {store.count('image')}) за {total:.1f} с"
    )
    if args.seed:
        write_seed()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
