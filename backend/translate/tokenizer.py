# -*- coding: utf-8 -*-
"""Токенизатор Marian своими руками: sentencepiece + vocab.json.

Зачем не transformers: рантайм проекта — onnxruntime, а пакет transformers
тянет за собой torch. MarianTokenizer при этом простой:

* вход энкодера = piece'ы `source.spm` → id из vocab.json, в конце `</s>`;
* выход декодера = id → piece из vocab.json, склейка без пробелов, `▁` →
  пробел, служебные токены выкидываются.

Словарь общий для обеих сторон (так устроен OPUS-MT), spm-файлы — по одному
на сторону. Сверено с AutoTokenizer строка в строку (см. тесты).
"""

from __future__ import annotations

import json
from pathlib import Path

import sentencepiece as spm


class MarianTokenizerLite:
    """encode(text) → ids для энкодера; decode(ids) → текст перевода."""

    def __init__(self, folder: str | Path) -> None:
        folder = Path(folder)
        with open(folder / "vocab.json", encoding="utf-8") as fh:
            self.vocab: dict[str, int] = json.load(fh)
        self.inverse: dict[int, str] = {i: t for t, i in self.vocab.items()}
        # Загрузка из байтов, а не по пути: C++ sentencepiece не открывает
        # файлы на кириллических путях Windows (D:\\мониторинг\\...).
        self.source_spm = spm.SentencePieceProcessor(
            model_proto=(folder / "source.spm").read_bytes()
        )
        # target.spm нужен декодеру: словарь общий, но нормализация spm у
        # сторон разная, а decode идёт по piece'ам без второго прохода spm.
        self.unk_id = self.vocab["<unk>"]
        self.eos_id = self.vocab["</s>"]
        self.pad_id = self.vocab["<pad>"]

    def encode(self, text: str) -> list[int]:
        """Текст → id'ы + `</s>` в конце, как у HF MarianTokenizer."""
        pieces = self.source_spm.encode(text, out_type=str)
        ids = [self.vocab.get(piece, self.unk_id) for piece in pieces]
        return [*ids, self.eos_id]

    def decode(self, ids: list[int]) -> str:
        """id'ы перевода → текст: без спецтокенов, `▁` → пробел."""
        tokens = [
            self.inverse[int(token)]
            for token in ids
            if int(token) not in (self.eos_id, self.pad_id, self.unk_id)
        ]
        return "".join(tokens).replace("▁", " ").strip()
