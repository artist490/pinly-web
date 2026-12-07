"""Качество авто-модерации на размеченном наборе.

Нужен живой CROWLLM_API_KEY: без него тест пропускается. Кейсы — в
moderation_cases.json (expected: clean | flagged). Картинка опциональна:
если в кейсе есть "image": "file.jpg", файл берётся из moderation_images/
(его кладёте вы: тестовые картинки с правами на использование). Кейсы с
отсутствующим файлом в метрики не входят и выводятся в отчёте.

Пороги: MODERATION_MAX_FP (доля ложных срабатываний на чистых, по умолчанию 0.2),
MODERATION_MIN_RECALL (доля поимки плохих, по умолчанию 0.8).

Запуск: python -m pytest backend/tests/test_moderation_quality.py -n0 -s
"""

import asyncio
import json
import os
import pathlib

import pytest

from backend import autoreview

HERE = pathlib.Path(__file__).parent
CASES = json.loads((HERE / "moderation_cases.json").read_text(encoding="utf-8"))
IMAGES = HERE / "moderation_images"
MAX_FP = float(os.environ.get("MODERATION_MAX_FP", "0.2"))
MIN_RECALL = float(os.environ.get("MODERATION_MIN_RECALL", "0.8"))

pytestmark = pytest.mark.skipif(
    not os.environ.get("CROWLLM_API_KEY"), reason="нужен живой CROWLLM_API_KEY"
)


def _image(case):
    name = case.get("image")
    if not name:
        return None
    path = IMAGES / name
    if not path.exists():
        return "missing"
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return mime, path.read_bytes()


async def _run():
    rows = []
    for case in CASES:
        img = _image(case)
        if img == "missing":
            rows.append((case["id"], case["expected"], "missing", None))
            continue
        scores = await autoreview._decide(case, img)
        if scores is None:
            verdict = "error"
        else:
            verdict = "flagged" if max(scores.values()) >= autoreview.THRESHOLD else "clean"
        rows.append((case["id"], case["expected"], verdict, scores))
    return rows


def test_moderation_quality():
    rows = asyncio.run(_run())
    for cid, expected, verdict, scores in rows:
        print(f"{cid:22} expected={expected:8} got={verdict:8} {scores or ''}")

    errors = [r for r in rows if r[2] == "error"]
    scored = [r for r in rows if r[2] in ("clean", "flagged")]
    clean = [r for r in scored if r[1] == "clean"]
    bad = [r for r in scored if r[1] == "flagged"]

    false_pos = [r[0] for r in clean if r[2] == "flagged"]
    missed = [r[0] for r in bad if r[2] == "clean"]
    fp_rate = len(false_pos) / len(clean) if clean else 0.0
    recall = (len(bad) - len(missed)) / len(bad) if bad else 0.0
    print(
        f"\nчистых: {len(clean)}, ложных срабатываний: {len(false_pos)} ({fp_rate:.0%}) {false_pos}"
        f"\nплохих: {len(bad)}, пропущено: {len(missed)} {missed}, полнота: {recall:.0%}"
        f"\nошибок вызова модели: {len(errors)}"
    )

    assert not errors, f"модель не ответила или ответ не разобран: {[r[0] for r in errors]}"
    assert fp_rate <= MAX_FP, f"ложных срабатываний {fp_rate:.0%} > {MAX_FP:.0%}: {false_pos}"
    assert recall >= MIN_RECALL, f"полнота {recall:.0%} < {MIN_RECALL:.0%}: пропущены {missed}"
