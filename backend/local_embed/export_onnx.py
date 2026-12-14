# -*- coding: utf-8 -*-
"""Экспорт ruCLIP в ONNX и int8-квантизация (разовый шаг, не рантайм).

    python -m backend.local_embed.export_onnx

Что делает:
1. качает веса (если их нет) в backend/models/ruclip-b32;
2. собирает модель по config.json и грузит state_dict;
3. экспортирует две башни отдельно — vision.onnx и text.onnx, у обеих
   батч динамический, на выходе L2-нормированный вектор 512;
4. динамически квантует в int8: vision_int8.onnx / text_int8.onnx.

fp32-ONNX (≈ 640 МБ вместе) удаляется после успешной квантизации: рантайм
берёт int8, а лишние файлы в backend/models только путают.

torch нужен только здесь. Рантайм живёт на onnxruntime (см. encoder.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from . import weights


def _build_model(folder: Path):
    import torch

    from .model import CLIP

    torch.set_grad_enabled(False)
    # Fused SDPA не экспортируется в ONNX стабильно — считаем attention явно.
    torch.backends.mha.set_fastpath_enabled(False)

    model = CLIP.build_from_config(weights.config())
    state = torch.load(folder / weights.WEIGHTS, map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    return model.eval()


class VisionTower:
    """Башня картинок как nn.Module: torch.onnx.export принимает модуль, а не
    метод — иначе падает на `model.modules()`.
    """

    def __init__(self, model) -> None:
        import torch.nn as nn

        class _Tower(nn.Module):
            def __init__(self, model) -> None:
                super().__init__()
                self.model = model

            def forward(self, pixel_values):
                features = self.model.visual(pixel_values)
                return features / features.norm(dim=-1, keepdim=True)

        self.module = _Tower(model)


class TextTower:
    """Башня текста. Экспортировать `model.encode_text` напрямую нельзя: внутри
    `torch.where(input_ids == eos)` — поиск индекса, который при динамическом
    батче даёт лишние узлы. Позиция eos считается argmax по булевой маске.
    """

    def __init__(self, model, eos_id: int = 3) -> None:
        import torch
        import torch.nn as nn

        class _Tower(nn.Module):
            def __init__(self, model, eos_id: int) -> None:
                super().__init__()
                self.model = model
                self.eos_id = eos_id

            def forward(self, input_ids):
                model = self.model
                x = model.token_embedding(input_ids)
                x = x + model.positional_embedding
                x = x.permute(1, 0, 2)
                x = model.transformer(x)
                x = x.permute(1, 0, 2)
                x = model.ln_final(x)
                eos_pos = (input_ids == self.eos_id).int().argmax(dim=1)
                features = x[torch.arange(x.shape[0]), eos_pos] @ model.text_projection
                return features / features.norm(dim=-1, keepdim=True)

        self.module = _Tower(model, eos_id)


def _export(module, args, path: Path, input_names: list[str], dynamic_axes: dict) -> None:
    import torch

    torch.onnx.export(
        module,
        args,
        str(path),
        input_names=input_names,
        output_names=["features"],
        dynamic_axes=dynamic_axes,
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
    )


def _ascii_workdir() -> Path:
    """Каталог с ASCII-путем для квантизации.

    onnxruntime пишет промежуточный `*-inferred.onnx` рядом с моделью и на пути
    с кириллицей (D:\мониторинг\...) не находит его же. Поэтому
    квантизация идёт во временном каталоге, а результат переезжает на место.
    """
    import tempfile

    return Path(tempfile.mkdtemp(prefix="ruclip-quant-"))


def _quantize(src: Path, dst: Path) -> None:
    import shutil

    from onnxruntime.quantization import QuantType, quantize_dynamic

    work = _ascii_workdir()
    local_src = work / "model.onnx"
    local_dst = work / "model_int8.onnx"
    shutil.copyfile(src, local_src)
    try:
        quantize_dynamic(str(local_src), str(local_dst), weight_type=QuantType.QInt8)
        shutil.move(str(local_dst), dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    folder = weights.ensure_weights()
    cfg = weights.config()
    context = int(cfg["context_length"])
    size = int(cfg["image_resolution"])

    model = _build_model(folder)
    vision_tower = VisionTower(model).module
    text_tower = TextTower(model, eos_id=3).module
    import torch

    pixel = torch.randn(2, 3, size, size, dtype=torch.float32)
    ids = torch.zeros(2, context, dtype=torch.long)
    ids[:, 0] = 2
    ids[:, 1] = 3

    vision_fp32 = folder / "vision.onnx"
    text_fp32 = folder / "text.onnx"
    if "--quantize-only" in sys.argv:
        if not (vision_fp32.exists() and text_fp32.exists()):
            print("нет fp32-ONNX для --quantize-only", file=sys.stderr)
            return 2
        print("экспорт пропущен: fp32-ONNX уже на месте")
    else:
        _run_export(vision_tower, text_tower, pixel, ids, vision_fp32, text_fp32)

    _finish_quantize(folder, vision_fp32, text_fp32, pixel, ids)
    return 0


def _run_export(vision_tower, text_tower, pixel, ids, vision_fp32: Path, text_fp32: Path) -> None:
    print("экспорт vision…")
    _export(
        vision_tower,
        (pixel,),
        vision_fp32,
        ["pixel_values"],
        {"pixel_values": {0: "batch"}, "features": {0: "batch"}},
    )
    print("экспорт text…")
    _export(
        text_tower,
        (ids,),
        text_fp32,
        ["input_ids"],
        {"input_ids": {0: "batch"}, "features": {0: "batch"}},
    )

def _finish_quantize(folder: Path, vision_fp32: Path, text_fp32: Path, pixel, ids) -> None:
    """int8 + проверка расхождения с fp32 + уборка fp32-ONNX."""
    print("квантизация int8…")
    _quantize(vision_fp32, folder / "vision_int8.onnx")
    _quantize(text_fp32, folder / "text_int8.onnx")

    # Проверка в цифрах: int8 не должен разъехаться с fp32 по косинусу.
    import onnxruntime as ort

    def run(path: Path, feed: dict[str, np.ndarray]) -> np.ndarray:
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        return session.run(None, feed)[0]

    pixel_np = pixel.numpy()
    ids_np = ids.numpy()
    cos_image = float(
        np.sum(run(vision_fp32, {"pixel_values": pixel_np}) * run(folder / "vision_int8.onnx", {"pixel_values": pixel_np}), axis=1).min()
    )
    cos_text = float(
        np.sum(run(text_fp32, {"input_ids": ids_np}) * run(folder / "text_int8.onnx", {"input_ids": ids_np}), axis=1).min()
    )

    vision_fp32.unlink(missing_ok=True)
    text_fp32.unlink(missing_ok=True)

    for name in ("vision_int8.onnx", "text_int8.onnx"):
        size_mb = (folder / name).stat().st_size / 1048576
        print(f"{name}: {size_mb:.1f} МБ")
    print(f"косинус fp32 vs int8: vision {cos_image:.5f}, text {cos_text:.5f}")
    if min(cos_image, cos_text) < 0.98:
        print("ВНИМАНИЕ: int8 разошёлся с fp32 больше 0.02 — проверьте выдачу поиска", file=sys.stderr)
    return None


if __name__ == "__main__":
    raise SystemExit(main())
