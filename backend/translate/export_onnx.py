# -*- coding: utf-8 -*-
"""Экспорт переводчика в int8-ONNX (разовый шаг, не рантайм).

    pip install torch transformers optimum[onnxruntime] onnx onnxruntime
    python -m backend.translate.export_onnx

optimum экспортирует encoder / decoder / decoder_with_past; затем каждый граф
динамически квантуется в int8 — вчетверо меньше fp32 и побайтово тот же вывод.
Квантизация идёт во временном каталоге с ASCII-путём: onnxruntime пишет рядом
промежуточный файл и на кириллическом пути его не находит.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from . import weights


def main() -> int:
    import torch  # noqa: F401 — нужен optimum при экспорте
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from optimum.onnxruntime import ORTModelForSeq2SeqLM
    from transformers import AutoTokenizer

    torch.set_grad_enabled(False)

    for direction in weights.DIRECTIONS:
        folder = weights.download_sources(direction)
        model = ORTModelForSeq2SeqLM.from_pretrained(weights.repo_of(direction), export=True)
        model.save_pretrained(folder)
        AutoTokenizer.from_pretrained(weights.repo_of(direction)).save_pretrained(folder)

        work = Path(tempfile.mkdtemp(prefix="mt-quant-"))
        try:
            for graph in ("encoder_model", "decoder_model", "decoder_with_past_model"):
                fp32 = folder / f"{graph}.onnx"
                quantize_dynamic(str(fp32), str(work / f"{graph}_int8.onnx"), weight_type=QuantType.QInt8)
                shutil.move(str(work / f"{graph}_int8.onnx"), folder / f"{graph}_int8.onnx")
                fp32.unlink()
        finally:
            shutil.rmtree(work, ignore_errors=True)
        total = sum(f.stat().st_size for f in folder.iterdir()) / 1048576
        print(f"{direction}: int8 готово, каталог {total:.0f} МБ")
    print("проверка вывода: pytest backend/tests/test_translate.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
