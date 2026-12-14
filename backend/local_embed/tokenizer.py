# -*- coding: utf-8 -*-
"""Токенизатор ruCLIP на чистом Python.

Веса ruCLIP обучены с YouTokenToMe (BPE), и пакет `youtokentome` на Python 3.13
не собирается: это C++-расширение без готовых wheel'ов. Модель `bpe.model` —
не protobuf и не бинарник, а обычный текст (см. `BPEState::dump` в исходниках
youtokentome):

    <сколько пар codepoint→id> <сколько правил склейки>
    <codepoint> <token_id>        × первое число
    <x> <y> <z>                   × второе число  (правило: x + y → z)
    <unk> <pad> <bos> <eos>

Поэтому чтение модели и сама сегментация — сорок строк вместо сборки C++.
Алгоритм повторяет `BaseEncoder::encode_sentence`: слово разбивается на
символы с ведущим «▁» (пробел), затем применяются правила склейки в порядке
их номера (наименьший номер — первым), соседние нераспознанные символы
склеиваются в один unk-токен.
"""

from __future__ import annotations

from pathlib import Path

# youtokentome не пишет пробел как обычный символ: он использует
# служебную «кодовую точку» 9601 как маркер начала слова (utils.h:
# `const uint32_t SPACE_TOKEN = 9601`).
SPACE_CODEPOINT = 9601
# Псевдо-id для символов вне словаря: youtokentome нумерует их от 1e9,
# чтобы они гарантированно не склеились ни с чем.
UNKNOWN_BASE = 10**9
WHITESPACE = {0x20, 0x09, 0x0A, 0x0B, 0x0C, 0x0D}


class BpeTokenizer:
    """BPE-токенизатор в формате youtokentome, только чтение."""

    def __init__(self, path: str | Path) -> None:
        raw = Path(path).read_text(encoding="utf-8").split()
        pos = 0

        def take() -> int:
            nonlocal pos
            value = int(raw[pos])
            pos += 1
            return value

        n_chars, n_rules = take(), take()
        self.char2id: dict[int, int] = {}
        for _ in range(n_chars):
            codepoint, token_id = take(), take()
            self.char2id[codepoint] = token_id

        self.rules: list[tuple[int, int, int]] = []
        for _ in range(n_rules):
            self.rules.append((take(), take(), take()))

        self.unk_id, self.pad_id, self.bos_id, self.eos_id = take(), take(), take(), take()

        # Пара → номер правила: номер и есть приоритет склейки.
        self._rule_of: dict[tuple[int, int], int] = {}
        for index, (x, y, _z) in enumerate(self.rules):
            self._rule_of.setdefault((x, y), index)

        self.vocab_size = max(self.char2id.values(), default=0) + 1 + n_rules
        if SPACE_CODEPOINT not in self.char2id:
            raise ValueError("в модели нет маркера слова (9601) — это не BPE ruCLIP")
        # id маркера начала слова: с него начинается сегментация каждого слова
        self.space_id = self.char2id[SPACE_CODEPOINT]

    # ── сегментация ──────────────────────────────────────────────────────

    @staticmethod
    def _is_space(ch: str) -> bool:
        return ord(ch) in WHITESPACE

    def _word_ids(self, word: str) -> list[int]:
        """id'ы слова: «▁» + по символу; серии незнакомых символов — один токен."""
        ids: list[int] = [self.space_id]
        unknown_run = False
        unknown_index = 0
        for ch in word:
            token = self.char2id.get(ord(ch))
            if token is None:
                if not unknown_run:
                    unknown_index += 1
                    ids.append(UNKNOWN_BASE + unknown_index)
                    unknown_run = True
                continue
            unknown_run = False
            ids.append(token)
        return ids

    def _merge(self, ids: list[int]) -> list[int]:
        """Склейки по порядку правил: всегда самое раннее применимое правило."""
        ids = list(ids)
        while True:
            best_rule = None
            best_pos = -1
            for i in range(len(ids) - 1):
                rule = self._rule_of.get((ids[i], ids[i + 1]))
                if rule is not None and (best_rule is None or rule < best_rule):
                    best_rule, best_pos = rule, i
            if best_rule is None:
                return ids
            ids[best_pos : best_pos + 2] = [self.rules[best_rule][2]]

    def tokenize(self, text: str) -> list[int]:
        """id'ы подряд, без служебных токенов. Регистр приводит вызывающий."""
        text = text.rstrip()
        out: list[int] = []
        i = 0
        n = len(text)
        while i < n:
            while i < n and self._is_space(text[i]):
                i += 1
            start = i
            while i < n and not self._is_space(text[i]):
                i += 1
            if start == i:
                break
            for token in self._merge(self._word_ids(text[start:i])):
                # Нераспознанный символ = unk: модели его видеть не доводилось.
                out.append(self.unk_id if token >= UNKNOWN_BASE else token)
        return out

    # ── вход для CLIP ────────────────────────────────────────────────────

    def encode_for_clip(self, text: str, context_length: int = 77) -> list[int]:
        """`[bos] + токены (≤ context-2) + [eos]` + паддинг до context_length.

        Так же, как RuCLIPProcessor.encode_text: сначала нижний регистр,
        затем обрезка, затем bos/eos и нули в хвост.
        """
        tokens = self.tokenize(text.lower())[: context_length - 2]
        tokens = [self.bos_id, *tokens, self.eos_id]
        return tokens + [self.pad_id] * (context_length - len(tokens))


_cache: dict[str, BpeTokenizer] = {}


def load(path: str | Path) -> BpeTokenizer:
    key = str(path)
    tokenizer = _cache.get(key)
    if tokenizer is None:
        tokenizer = BpeTokenizer(path)
        _cache[key] = tokenizer
    return tokenizer
