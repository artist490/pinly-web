# -*- coding: utf-8 -*-
"""Скачивание весов локального NSFW-классификатора и проверка целостности.

Берём `unitary/unbiased-nsfw-classifier` (ViT-base-patch16-224, Apache-2.0 —
коммерческое использование разрешено, в отличие от MobileCLIP, см.
docs/ruclip-plan.md). Рантайм проекта — onnxruntime без torch (как ruCLIP),
поэтому нужен int8-ONNX-экспорт модели, а не pytorch_model.bin: официального
ONNX-билда у репозитория нет, его экспортируют один раз на машине с доступом
к HF и torch (см. `EXPORT.md` в этом каталоге). Модуль ничего не ломает, пока
файла весов нет: `weights_present()` → False и модерация мягко выключена.

Источник — Hugging Face. Качаем обычным urllib, а не huggingface_hub: одна
зависимость меньше, а версия хаба ломает старый API кэша (та же логика, что
в local_embed/weights.py).

Веса в git не входят: их кладёт `python -m backend.local_moderation download`
(или руками в $MODERATION_MODELS_DIR). Каталог можно подменить переменной
MODERATION_MODELS_DIR (тесты, второй стенд).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

REPO = "unitary/unbiased-nsfw-classifier"
REPO_URL = f"https://huggingface.co/{REPO}/resolve/main"

# Имена файлов у источника — как в репозитории модели (config читается рантаймом
# для mean/std/id2label). ONNX-файл — наш экспорт, его имя фиксировано.
CONFIG = "config.json"
PREPROCESSOR = "preprocessor_config.json"
WEIGHTS = "moderation_int8.onnx"

# Ожидаемые размеры с допуском: обрезанный файл должен отличаться, а не падать
# позже с непонятной ошибкой. ONNX int8 ViT-base ≈ 85–110 МБ — как раз в
# бюджет 100–300 МБ даже с метаданными. Границы широкие, байты HF/LFS
# округление никто не гарантирует.
EXPECTED_BYTES = {
    CONFIG: (200, 5_000),
    PREPROCESSOR: (200, 5_000),
    WEIGHTS: (70_000_000, 130_000_000),
}


def models_dir() -> Path:
    override = os.environ.get("MODERATION_MODELS_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "models" / "moderation"


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if sys.stderr.isatty() and total:
                    pct = done * 100 // total
                    sys.stderr.write(f"\r{dest.name}: {done >> 20} МБ / {total >> 20} МБ ({pct}%)")
                    sys.stderr.flush()
        if sys.stderr.isatty():
            sys.stderr.write("\n")
        tmp.replace(dest)
    except Exception as err:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"не удалось скачать {url}: {err}") from err


def weights_present() -> bool:
    """Достаточно ли файлов, чтобы классифицировать. config+preprocessor —
    метаданные рантайма; без ONNX классификатор выключен (как ruCLIP без весов)."""
    folder = models_dir()
    meta_ok = all(
        (folder / name).exists() and low <= (folder / name).stat().st_size <= high
        for name, (low, high) in ((CONFIG, EXPECTED_BYTES[CONFIG]), (PREPROCESSOR, EXPECTED_BYTES[PREPROCESSOR]))
    )
    if not meta_ok:
        return False
    low, high = EXPECTED_BYTES[WEIGHTS]
    return (folder / WEIGHTS).exists() and low <= (folder / WEIGHTS).stat().st_size <= high


def ensure_weights(force: bool = False) -> Path:
    """Скачать недостающие файлы модели. Возвращает каталог с весами.

    config и preprocessor_config тянутся из репозитория как есть; ONNX-файл —
    наш экспорт, которого в репозитории нет (поэтому ссылку на него не качаем:
    упадём с понятной ошибкой, если файла нет, и подскажем EXPORT.md).
    """
    folder = models_dir()
    for name in (CONFIG, PREPROCESSOR):
        dest = folder / name
        low, high = EXPECTED_BYTES[name]
        if dest.exists() and not force:
            size = dest.stat().st_size
            if low <= size <= high:
                continue
            dest.unlink()
        _download(f"{REPO_URL}/{name}", dest)
        size = dest.stat().st_size
        if not low <= size <= high:
            raise RuntimeError(f"{name}: неожиданный размер {size} байт (ждали {low}..{high})")

    dest = folder / WEIGHTS
    low, high = EXPECTED_BYTES[WEIGHTS]
    if dest.exists() and not force:
        size = dest.stat().st_size
        if not (low <= size <= high):
            dest.unlink()
    if not dest.exists():
        raise RuntimeError(
            f"{WEIGHTS} не найден в {folder}. Официального ONNX-билда у "
            f"{REPO} нет — экспортируйте int8-ONNX один раз (torch + optimum) и "
            f"положите файл. Шаги: backend/local_moderation/EXPORT.md"
        )
    size = dest.stat().st_size
    if not low <= size <= high:
        raise RuntimeError(f"{WEIGHTS}: неожиданный размер {size} байт (ждали {low}..{high})")
    return folder


def config() -> dict:
    with open(models_dir() / CONFIG, encoding="utf-8") as fh:
        return json.load(fh)


def preprocessor_config() -> dict:
    with open(models_dir() / PREPROCESSOR, encoding="utf-8") as fh:
        return json.load(fh)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Скачать веса локального NSFW-классификатора")
    parser.add_argument("--force", action="store_true", help="перекачать файлы заново")
    args = parser.parse_args()
    try:
        path = ensure_weights(force=args.force)
        print(f"веса локальной модерации: {path}")
    except RuntimeError as err:
        print(f"не удалось: {err}", file=sys.stderr)
        sys.exit(1)
