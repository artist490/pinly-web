# -*- coding: utf-8 -*-
"""Экспорт TrOCR в int8-ONNX (разовый шаг для разработчика, не рантайм).

    pip install torch transformers optimum[onnxruntime] onnx onnxruntime sentencepiece
    python -m backend.local_ocr.export_onnx

Что делает:
1. качает исходники `microsoft/trocr-small-printed` (конфиги, spm-токенизатор);
2. optimum экспортирует VisionEncoderDecoder: `encoder_model.onnx` +
   `decoder_model.onnx` (и `decoder_with_past_model.onnx`, если есть кэш);
3. каждый граф динамически квантуется в int8 (QInt8);
4. кладёт в `backend/models/ocr` только рантайм-файлы: int8-графы,
   `tokenizer.json` (быстрый XLM-R BPE), `config.json`,
   `generation_config.json`, `preprocessor_config.json`.

Экспорт идёт во временном каталоге с ASCII-путём: onnxruntime пишет рядом
промежуточные файлы и на кириллическом пути (D:\\мониторинг\\...) его не
находит — та же причина, что в backend/translate/export_onnx.py.

Веса в git не добавляются: модель ~60 МБ в int8, и без неё модуль штатно
выключен (`enabled() == False`). Экспорт требует torch и transformers, в
проде их нет.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from . import weights

# Файлы конфигов, которые нужны рантайму рядом с графами.
_RUNTIME_CONFIGS = ("config.json", "generation_config.json", "preprocessor_config.json")


def main() -> int:
    import torch  # noqa: F401 — нужен optimum при экспорте
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from optimum.onnxruntime import ORTModelForVision2Seq
    from transformers import AutoTokenizer

    torch.set_grad_enabled(False)

    folder = weights.download_sources()
    work = Path(tempfile.mkdtemp(prefix="ocr-export-"))
    try:
        model = ORTModelForVision2Seq.from_pretrained(weights.REPO, export=True)
        model.save_pretrained(work)

        # Быстрый токенизатор: из медленного spm получается tokenizer.json,
        # который читает библиотека tokenizers без transformers.
        tokenizer = AutoTokenizer.from_pretrained(weights.REPO, use_fast=True)
        tokenizer.save_pretrained(work)

        quant_dir = work / "int8"
        quant_dir.mkdir(exist_ok=True)
        graphs = sorted(
            p for p in work.glob("*_model.onnx") if not p.name.endswith("_int8.onnx")
        )
        if not graphs:
            raise RuntimeError("optimum не создал ONNX-графов в " + str(work))
        for fp32 in graphs:
            target = quant_dir / fp32.name.replace(".onnx", "_int8.onnx")
            quantize_dynamic(str(fp32), str(target), weight_type=QuantType.QInt8)

        folder.mkdir(parents=True, exist_ok=True)
        for done in quant_dir.glob("*_int8.onnx"):
            shutil.copy2(done, folder / done.name)
        for name in list(_RUNTIME_CONFIGS) + ["tokenizer.json"]:
            src = work / name
            if src.exists():
                shutil.copy2(src, folder / name)
            elif name in _RUNTIME_CONFIGS and (folder / name).exists():
                pass
            else:
                print(f"предупреждение: нет {name} в {work}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    total = sum(f.stat().st_size for f in folder.iterdir() if f.is_file()) / 1048576
    print(f"OCR: int8 готово, каталог {folder} ({total:.0f} МБ)")
    print("проверка: pytest backend/tests/test_local_ocr.py -q")
    return 0


if __name__ == "__main__":
    sys.exit(main())
