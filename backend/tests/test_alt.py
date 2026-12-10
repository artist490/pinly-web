# Alt-описание картинки от ИИ (jobs.handler "alt"): пишется один раз, без
# ключа модели не вызывается, правка текста пина его не трогает.

import asyncio

import pytest

from backend import jobs, nemotron, pins
from backend.db import connection

from conftest import PNG, upload


def _pin_row(pin_id):
    with connection() as conn:
        return dict(pins.row_by_id(conn, pin_id))


def _drain_queue():
    """Прогнать очередь вручную: задачи с задержкой (alt ставится с run_at
    в будущем) досрочно становятся готовыми."""
    with connection() as conn:
        conn.execute("update jobs set run_at = 0 where status = 'queued'")
    return asyncio.run(jobs.run_pending())


@pytest.fixture
def no_inline(monkeypatch):
    monkeypatch.delenv("PINLY_JOBS_INLINE", raising=False)


@pytest.fixture
def caption(monkeypatch):
    calls = {"n": 0}

    async def fake_caption(image_bytes, mime, category):
        calls["n"] += 1
        return "Рыжий кот спит на подоконнике."

    monkeypatch.setattr(nemotron, "nemotron_caption", fake_caption)
    # авто-модерация тоже в очереди: решающую модель подменяем, чтобы тесты
    # не ходили в сеть (та же схема, что в test_autoreview)
    from backend import autoreview

    async def no_verdict(pin, image_data):
        return {}

    monkeypatch.setattr(autoreview, "_decide", no_verdict)
    return calls


def test_alt_written_once(client, user, no_inline, monkeypatch, caption):
    monkeypatch.setenv("CROWLLM_API_KEY", "test-key")
    pin_id = upload(user, content=PNG).json()["pin"]["id"]

    # все задачи взяты из очереди; alt — последняя (ставилась с задержкой).
    # nemotron_caption зовётся и блоком подсказок в роутере (suggestedTitle),
    # поэтому точное число вызовов не asserting — проверяем эффект
    assert _drain_queue() == 3
    assert _pin_row(pin_id)["alt"] == "Рыжий кот спит на подоконнике."
    # выполненная задача удалена — повторный прогон ничего не делает
    assert _drain_queue() == 0


def test_alt_without_key_not_called(client, user, no_inline, monkeypatch, caption):
    monkeypatch.delenv("CROWLLM_API_KEY", raising=False)
    pin_id = upload(user, content=PNG).json()["pin"]["id"]
    assert _drain_queue() == 3  # задачи взяты и завершены
    assert caption["n"] == 0  # модель не звалась
    assert _pin_row(pin_id)["alt"] == ""


def test_alt_kept_after_title_update(client, user, no_inline, monkeypatch, caption):
    monkeypatch.setenv("CROWLLM_API_KEY", "test-key")
    pin_id = upload(user, content=PNG).json()["pin"]["id"]
    _drain_queue()
    # правка текста пина alt не трогает: описание картинки не зависит от названия
    client.patch(f"/api/pins/{pin_id}", json={"title": "Новое название"})
    assert _pin_row(pin_id)["alt"] == "Рыжий кот спит на подоконнике."


def test_cards_include_alt(client, user, no_inline, monkeypatch, caption):
    monkeypatch.setenv("CROWLLM_API_KEY", "test-key")
    pin_id = upload(user, content=PNG).json()["pin"]["id"]
    # до генерации alt пустой, карточка поле отдаёт
    assert client.get(f"/api/pin/{pin_id}").json()["alt"] == ""
    _drain_queue()
    assert client.get(f"/api/pin/{pin_id}").json()["alt"] == "Рыжий кот спит на подоконнике."


def test_unknown_pin_completes_silently(no_inline):
    """Пин удалён до обработки — задача завершается, а не падает в retry."""
    asyncio.run(jobs.enqueue("alt", {"pinId": "up-gone"}, delay_s=-1))
    assert asyncio.run(jobs.run_pending()) == 1
    with connection() as conn:
        left = conn.execute("select count(*) as c from jobs").fetchone()["c"]
    assert left == 0
