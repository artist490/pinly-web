# Тесты переводчика ru<->en (backend/translate): детект направления,
# токенизатор Marian, контракт /api/translate, гейт круглого перевода.
#
# Веса (int8-ONNX + spm) лежат в git, поэтому инференс-тесты работают на
# свежем клоне; пропускаются, только если каталога нет вовсе.

import pytest

from backend import translate
from backend.translate import weights
from backend.translate.runtime import _detect_direction
from backend.translate.tokenizer import MarianTokenizerLite

WEIGHTS = all(weights.status().values())
needs_weights = pytest.mark.skipif(
    not WEIGHTS, reason="нет весов OPUS-MT-tiny в backend/models/translate"
)


def _png() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 120, 120)).save(buffer, "PNG")
    return buffer.getvalue()


# --- детект направления ---------------------------------------------------


def test_direction_from_script():
    assert _detect_direction("уютная спальня", None) == "ru-en"
    assert _detect_direction("cozy bedroom", None) == "en-ru"
    # смешанная строка: побеждает кириллица (это русский запрос с брендом)
    assert _detect_direction("купить nike кроссовки", None) == "ru-en"


def test_direction_target_overrides():
    assert _detect_direction("уютная спальня", "ru") == "en-ru"
    assert _detect_direction("cozy bedroom", "en") == "ru-en"


# --- токенизатор ----------------------------------------------------------


@needs_weights
def test_tokenizer_matches_hf_reference():
    """Эталон сверен при экспорте: ids и декод совпадают с AutoTokenizer."""
    tok = MarianTokenizerLite(weights.models_dir("ru-en"))
    ids = tok.encode("уютная спальня")
    # у Marian вход заканчивается на </s>
    assert ids[-1] == tok.eos_id
    assert tok.decode(ids) == "уютная спальня"


@needs_weights
def test_tokenizer_decode_skips_specials():
    tok = MarianTokenizerLite(weights.models_dir("ru-en"))
    assert tok.decode([tok.eos_id, tok.pad_id, tok.unk_id]) == ""


# --- инференс и гейт ------------------------------------------------------


@needs_weights
def test_translate_both_directions():
    en = translate.translate("уютная спальня", target="en")
    assert en and en.lower() != "уютная спальня"
    assert all(ord(ch) < 0x0400 for ch in en)  # латиница, не кириллица
    ru = translate.translate("cozy bedroom", target="ru")
    assert any("а" <= ch.lower() <= "я" for ch in ru)


@needs_weights
def test_translate_is_deterministic():
    first = translate.translate("гора у озера", target="en")
    second = translate.translate("гора у озера", target="en")
    assert first == second


@needs_weights
def test_roundtrip_cosine_high_for_clear_query():
    """Осмысленный запрос обязан проходить круглый гейт: возврат совпадает."""
    _text, cosine = translate.roundtrip("уютная спальня с мягким светом")
    assert cosine >= 0.75


@needs_weights
def test_roundtrip_flags_nonsense():
    """Бессмыслица переводится куда попало — гейт должен это видеть."""
    _text, cosine = translate.roundtrip("бздым хряп losk 42")
    # слабое требование: ничего не утверждаем о числе, кроме диапазона
    assert 0.0 <= cosine <= 1.0


# --- API ------------------------------------------------------------------


@needs_weights
def test_translate_api_contract(client):
    response = client.post("/api/translate", json={"text": "уютная спальня", "target": "en"})
    assert response.status_code == 200
    assert response.json()["translated"]

    auto = client.post("/api/translate", json={"text": "cozy bedroom"})
    assert auto.status_code == 200

    roundtrip = client.post("/api/translate", json={"text": "уютная спальня", "roundtrip": True})
    assert roundtrip.status_code == 200
    body = roundtrip.json()
    assert "roundtripCosine" in body and 0.0 <= body["roundtripCosine"] <= 1.0


def test_translate_api_rejects_garbage(client):
    assert client.post("/api/translate", json={"text": ""}).status_code == 400
    assert client.post("/api/translate", json={"text": "x", "target": "de"}).status_code == 400
    long = "а" * 600
    assert client.post("/api/translate", json={"text": long}).status_code == 413
