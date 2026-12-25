# Автоперевод названия и описания пина на русский (шаг translate в
# backend/processing.py): локальный OPUS-MT-tiny, офлайн, не гейтит
# публикацию. Инференс подменяется — сеть и веса в тестах не нужны.

import asyncio

import pytest

from backend import jobs, processing
from backend.db import connection

from conftest import PNG, upload


@pytest.fixture
def translator(monkeypatch):
    """Подмена переводчика: holder['calls'] — (текст, target) вызовов."""
    holder = {"calls": [], "error": None}

    def fake_translate(text, target=None):
        holder["calls"].append((text, target))
        if holder["error"] is not None:
            raise holder["error"]
        return f"[ru] {text}"

    monkeypatch.setattr(processing.translate, "enabled", lambda: True)
    monkeypatch.setattr(processing.translate, "translate", fake_translate)
    return holder


def _drain():
    with connection() as conn:
        conn.execute("update jobs set run_at = 0 where status = 'queued'")
    return asyncio.run(jobs.run_pending())


def _steps(client, user, pin_id):
    track = client.get(f"/api/pins/{pin_id}/processing", cookies=user["cookies"]).json()
    return {s["step"]: s for s in track["steps"]}


def test_english_pin_is_translated(client, user, translator):
    pin = upload(
        user, title="Cozy bedroom", description="Warm light and wood"
    ).json()["pin"]
    # оригинал не подменяется, перевод живёт отдельными полями карточки
    assert pin["title"] == "Cozy bedroom"
    assert pin["description"] == "Warm light and wood"
    assert pin["titleTranslated"] == "[ru] Cozy bedroom"
    assert pin["descriptionTranslated"] == "[ru] Warm light and wood"
    assert pin["status"] == "published"

    fresh = client.get(f"/api/pin/{pin['id']}").json()
    assert fresh["titleTranslated"] == "[ru] Cozy bedroom"
    assert _steps(client, user, pin["id"])["translate"]["status"] == "done"
    # направление задано явно: модель не должна угадывать по письменности
    assert all(target == "ru" for _text, target in translator["calls"])


def test_russian_pin_is_not_translated(client, user, translator):
    pin = upload(user, title="Уютная спальня", description="Тёплый свет").json()["pin"]
    assert "titleTranslated" not in pin
    assert "descriptionTranslated" not in pin
    assert translator["calls"] == []
    step = _steps(client, user, pin["id"])["translate"]
    assert step["status"] == "skipped"
    assert step["detail"]["reason"] == "already_ru"


def test_translator_disabled_skips(client, user, monkeypatch):
    monkeypatch.setattr(processing.translate, "enabled", lambda: False)
    pin = upload(user, title="Cozy bedroom").json()["pin"]
    assert pin["status"] == "published"
    assert "titleTranslated" not in pin


def test_translation_error_does_not_block_publication(client, user, translator):
    translator["error"] = RuntimeError("модель упала")
    pin = upload(user, title="Cozy bedroom").json()["pin"]
    # перевод — удобство, а не гейт: пин публикуется и без него
    assert pin["status"] == "published"
    assert "titleTranslated" not in pin
    step = _steps(client, user, pin["id"])["translate"]
    assert step["status"] == "failed"
    assert "модель упала" in step["detail"]["error"]


def test_edit_clears_and_retranslates(client, user, translator):
    pin = upload(user, title="Old title").json()["pin"]
    assert pin["titleTranslated"] == "[ru] Old title"

    edited = client.patch(
        f"/api/pins/{pin['id']}",
        json={"title": "New title"},
        cookies=user["cookies"],
    ).json()["pin"]
    assert edited["title"] == "New title"
    assert edited["titleTranslated"] == "[ru] New title"


def test_long_description_is_chunked(translator):
    text = " ".join(["word"] * 200)  # одно «предложение» длиннее куска
    result = processing._translate_text(text)
    assert result.startswith("[ru] ")
    assert len(translator["calls"]) > 1
    assert all(len(chunk) <= processing._TRANSLATE_CHUNK_CHARS for chunk, _ in translator["calls"])
