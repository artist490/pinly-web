# Локальная цензура (backend/autoreview.py + processing.py) без внешней
# модели: вероятность nsfw задаёт подмена классификатора, вердикты —
# статусы пина. Полный проход цепочки живёт в test_processing.py; здесь
# только сам счётчик вероятности и его ветки.

import pytest

from backend import autoreview, processing

from conftest import PNG, upload


@pytest.fixture
def moderation(monkeypatch):
    holder = {"nsfw": 0.01}

    def fake_classify(_data):
        return {"sfw": 1.0 - holder["nsfw"], "nsfw": holder["nsfw"]}

    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: True)
    monkeypatch.setattr(
        processing.local_moderation, "classify_image_bytes", fake_classify
    )
    return holder


def test_local_decide_reads_nsfw_probability(moderation):
    assert autoreview._local_decide(("image/png", PNG)) == pytest.approx(0.01)
    moderation["nsfw"] = 0.87
    assert autoreview._local_decide(("image/png", PNG)) == pytest.approx(0.87)


def test_clean_pin_published_flagged_pin_rejected(client, user, moderation):
    moderation["nsfw"] = 0.01
    clean = upload(user, content=PNG).json()["pin"]  # inline-обработка
    assert clean["status"] == "published"
    assert client.get(f"/api/pin/{clean['id']}").status_code == 200

    moderation["nsfw"] = 0.95
    flagged = upload(user, content=PNG).json()["pin"]
    assert flagged["status"] == "rejected"
    assert client.get(f"/api/pin/{flagged['id']}").status_code == 404


def test_no_local_model_skips_censorship(user, monkeypatch):
    # весов нет (enabled False) — цензура skipped, пин публикуется:
    # внешнего фолбэка у цепочки больше нет и не будет
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    pin = upload(user, content=PNG).json()["pin"]
    assert pin["status"] == "published"
