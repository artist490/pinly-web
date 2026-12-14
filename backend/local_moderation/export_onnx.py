# -*- coding: utf-8 -*-
"""Экспорт NSFW-классификатора в int8-ONNX (разовый шаг, не рантайм).

    pip install torch transformers onnx onnxruntime
    python -m backend.local_moderation.export_onnx

Делает ровно три вещи: тянет веса `Falconsai/nsfw_image_detection` с Hugging
Face, экспортирует ViT-base-patch16-224 в ONNX и динамически квантует в int8
(≈86 МБ вместо 350 МБ fp32). Рядом кладутся `config.json` и
`preprocessor_config.json` — из них рантайм берёт mean/std и порядок классов.

Квантизация идёт во временном каталоге с ASCII-путём: onnxruntime пишет
рядом промежуточный `*-inferred.onnx` и на кириллическом пути (`D:\\мониторинг\\…`)
не находит его. Тот же приём, что в local_embed/export_onnx.py.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from . import weights


def _export(folder: Path) -> Path:
    import torch
    from transformers import ViTForImageClassification

    torch.set_grad_enabled(False)
    model = ViTForImageClassification.from_pretrained(weights.REPO)
    model.eval()

    size = 224
    dummy = torch.zeros(1, 3, size, size, dtype=torch.float32)
    raw = folder / "moderation_fp32.onnx"
    torch.onnx.export(
        model,
        (dummy,),
        str(raw),
        input_names=["pixel_values"],
        output_names=["logits"],
        dynamic_axes={"pixel_values": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
    )
    return raw


def _quantize(src: Path, dst: Path) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    work = Path(tempfile.mkdtemp(prefix="nsfw-quant-"))
    local_src = work / "model.onnx"
    local_dst = work / "model_int8.onnx"
    shutil.copyfile(src, local_src)
    try:
        quantize_dynamic(str(local_src), str(local_dst), weight_type=QuantType.QInt8)
        shutil.move(str(local_dst), dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    folder = weights.models_dir()
    folder.mkdir(parents=True, exist_ok=True)

    # config + preprocessor_config качаются без torch — тем же путём, что и в
    # обычном `download`, чтобы рантайм видел mean/std и id2label.
    weights.download_configs()

    raw = _export(folder)
    target = folder / weights.WEIGHTS
    _quantize(raw, target)
    raw.unlink(missing_ok=True)

    size_mb = target.stat().st_size / 1048576
    print(f"{weights.WEIGHTS}: {size_mb:.1f} МБ в {folder}")
    if not 70 <= size_mb <= 130:
        print("ВНИМАНИЕ: размер вне ожидаемых 70–130 МБ", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
