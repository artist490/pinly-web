# -*- coding: utf-8 -*-
"""Экспорт BLIP image captioning в ONNX (разовый шаг, не рантайм).

    pip install torch transformers optimum[onnxruntime] onnx onnxruntime
    python -m backend.local_caption.export_onnx

Веса ~990 МБ fp32 (Salesforce/blip-image-captioning-base, BSD-3-Clause),
в git их не кладём. Скрипт скачивает модель, экспортирует ONNX-графы и
`tokenizer.json` в `backend/models/caption` (или CAPTION_MODELS_DIR).
После экспорта можно динамически квантовать графы в int8 (--int8).
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from . import weights


def _quantize(path: Path, suffix: str = "_int8") -> Path:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    work = Path(tempfile.mkdtemp(prefix="caption-quant-"))
    try:
        target = work / f"{path.stem}{suffix}.onnx"
        quantize_dynamic(str(path), str(target), weight_type=QuantType.QInt8)
        out = path.with_name(target.name)
        shutil.move(str(target), out)
        path.unlink()
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    do_quantize = "--int8" in argv

    import torch  # noqa: F401 — нужен optimum при экспорте
    from optimum.onnxruntime import ORTModelForVision2Seq
    from transformers import AutoTokenizer

    torch.set_grad_enabled(False)
    folder = weights.models_dir()
    folder.mkdir(parents=True, exist_ok=True)

    print(f"экспорт {weights.MODEL_REPO} -> {folder} (может занять несколько минут)")
    model = ORTModelForVision2Seq.from_pretrained(weights.MODEL_REPO, export=True)
    model.save_pretrained(folder)
    AutoTokenizer.from_pretrained(weights.MODEL_REPO).save_pretrained(folder)

    # Optimum для BLIP кладёт vision_model.onnx + decoder_model.onnx
    # (иногда ещё decoder_with_past_model.onnx). Рантайм использует первые два;
    # with_past нам не нужен — удаляем, чтобы не раздувать каталог.
    with_past = folder / "decoder_with_past_model.onnx"
    if with_past.exists():
        with_past.unlink()

    # Гарантируем tokenizer.json (быстрый токенизатор для библиотеки tokenizers).
    if not (folder / weights.TOKENIZER_FILE).exists():
        AutoTokenizer.from_pretrained(weights.MODEL_REPO).save_pretrained(folder)

    if do_quantize:
        for name in ("vision_model.onnx", "decoder_model.onnx", "model.onnx"):
            path = folder / name
            if path.exists():
                _quantize(path)

    total = sum(f.stat().st_size for f in folder.iterdir() if f.is_file()) / 1048576
    print(f"готово: {folder}, {total:.0f} МБ")
    print(f"проверка: CaptureModelsDir={folder} python -m backend.local_caption")
    return 0


if __name__ == "__main__":
    sys.exit(main())
