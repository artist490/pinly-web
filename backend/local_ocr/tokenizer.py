# -*- coding: utf-8 -*-
"""Токенизатор TrOCR своими руками: `tokenizer.json` через `tokenizers`.

Декодер TrOCR — RoBERTa (XLM-R BPE), в HF-репозитории лежит только медленный
`sentencepiece.bpe.model`. Экспорт кладёт рядом быстрый `tokenizer.json`, и
рантайму хватает Rust-библиотеки `tokenizers`: transformers и torch не нужны.

Отдельного encode нет: OCR только декодирует id, которые выбрала жадная
генерация. Служебные токены (pad/eos/bos) отбрасываются и до декодера, и
флагом `skip_special_tokens`; пустые строки схлопываются в "".
"""

from __future__ import annotations

from pathlib import Path

from tokenizers import Tokenizer


class TrocrTokenizer:
    """decode(ids) → строка распознанного текста."""

    def __init__(self, folder: str | Path, special_ids: dict | None = None) -> None:
        folder = Path(folder)
        path = folder / "tokenizer.json"
        # Читаем текстом, а не путём: файл на кириллическом пути Windows
        # (D:\\мониторинг\\...) надёжнее открывать через Python.
        raw = path.read_text(encoding="utf-8")
        self._tokenizer = Tokenizer.from_str(raw)
        specials = special_ids or {}
        self.pad_id = int(specials.get("pad_token_id", 1))
        self.bos_id = int(specials.get("bos_token_id", 0))
        self.eos_id = int(specials.get("eos_token_id", 2))
        self.decoder_start_id = int(specials.get("decoder_start_token_id", self.eos_id))

    def decode(self, ids: list[int]) -> str:
        """id'ы генерации → текст без спецтокенов и лишних пробелов."""
        skip = {self.pad_id, self.bos_id, self.eos_id}
        kept = [int(token) for token in ids if int(token) not in skip]
        if not kept:
            return ""
        text = self._tokenizer.decode(kept, skip_special_tokens=True)
        return " ".join(text.split())
