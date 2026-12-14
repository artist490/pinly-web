# -*- coding: utf-8 -*-
"""CLI локальной модерации:

* `python -m backend.local_moderation download [--force]` — скачать config и
  preprocessor_config из репозитория; ONNX-файл репозиторий не отдаёт (его
  экспортируют — см. EXPORT.md), поэтому здесь он НЕ качается: отсутствие файла
  — понятная ошибка с подсказкой, а не тихое выключение;
* `python -m backend.local_moderation classify <файл>` — классифицировать картинку
  (требует весов; без них — аккуратное «выключено», код 0);
* `python -m backend.local_moderation status` — диагностика (включено/веса/путь).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import weights
from .runtime import classify_image_bytes, enabled, status


def _cmd_download(args: argparse.Namespace) -> int:
    try:
        path = weights.ensure_weights(force=args.force)
        print(f"метаданные модели: {path}")
        if not (path / weights.WEIGHTS).exists():
            print(
                f"внимание: {weights.WEIGHTS} не найден — локальная модерация выключена. "
                "Экспорт int8-ONNX: backend/local_moderation/EXPORT.md",
                file=sys.stderr,
            )
            return 1
        return 0
    except RuntimeError as err:
        print(f"не удалось: {err}", file=sys.stderr)
        return 1


def _cmd_classify(args: argparse.Namespace) -> int:
    if not enabled():
        print("локальная модерация выключена (нет весов)")
        return 0
    data = Path(args.file).read_bytes()
    probs = classify_image_bytes(data)
    if probs is None:
        print("классификация не сработала (см. лог)")
        return 1
    for label, p in probs.items():
        print(f"{label}: {p:.4f}")
    return 0


def _cmd_status(_args: argparse.Namespace) -> int:
    info = status()
    print(f"enabled: {info['enabled']}")
    print(f"model: {info.get('model')}")
    print(f"folder: {info.get('folder')}")
    print(f"loaded: {info.get('loaded')}")
    if info.get("labels"):
        print(f"labels: {info['labels']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.local_moderation")
    sub = parser.add_subparsers(dest="cmd", required=True)

    dl = sub.add_parser("download", description="Скачать метаданные модели")
    dl.add_argument("--force", action="store_true", help="перекачать файлы заново")
    dl.set_defaults(func=_cmd_download)

    cf = sub.add_parser("classify", description="Классифицировать картинку")
    cf.add_argument("file", help="путь к изображению")
    cf.set_defaults(func=_cmd_classify)

    st = sub.add_parser("status", description="Диагностика локальной модерации")
    st.set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
