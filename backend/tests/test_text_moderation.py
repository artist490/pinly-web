# Локальная текстовая модерация (backend/local_text_moderation): три
# ONNX-модели на реальных весах (лежат в git) + их место в пайплайне пина
# и в комментариях. Сеть не трогается.

import asyncio
import sqlite3

import pytest

from backend import jobs, local_text_moderation as tm, processing
from backend.db import DB_PATH, connection

from conftest import PNG, upload

needs_weights = pytest.mark.skipif(not tm.enabled(), reason="нет весов текстовой модерации")


def db(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _drain():
    with connection() as conn:
        conn.execute("update jobs set run_at = 0 where status = 'queued'")
    return asyncio.run(jobs.run_pending())


@pytest.fixture
def no_inline(monkeypatch):
    monkeypatch.delenv("PINLY_JOBS_INLINE", raising=False)


# --- классификаторы на примерах -----------------------------------------


@needs_weights
def test_profanity_and_insult_rejected():
    safe = tm.assess("Привет! Как дела? Давай встретимся завтра в 19:00")
    assert safe["verdict"] == "pass"
    assert safe["toxicity"]["toxic"] < 0.2

    bad = tm.assess("Иди нахуй, тварь")
    assert bad["verdict"] == "rejected"
    assert bad["toxicity"]["toxic"] >= 0.75
    assert bad["reportReason"] == "offensive"
    assert "оскорбления" in bad["summary"] or "нецензурная" in bad["summary"]


@needs_weights
def test_profanity_glued_to_words_is_caught():
    """Мат, слитый с другими словами, BPE-токенизатор не режет на корень и
    нейросеть видит мусорный токен — лексикон обязан додавать."""
    glued = [
        "нахуясука",
        "отъебисука",
        "заебисука",
        "сукабля",
        "пиздецбля",
        "хуйня",
        "н4хуй",
        "пиз3дец",
        "нах.уй",
        "бляяяя",
    ]
    for text in glued:
        result = tm.assess(text)
        assert result["verdict"] == "rejected", (text, result["summary"])
        assert "toxicity" in {v["type"] for v in result["violations"]}, text


@needs_weights
def test_single_profanity_diluted_in_long_text_is_caught():
    long_text = (
        "Утро началось с того, что будильник прозвонил позже. Я вскочил, оделся, "
        "схватил сумку и выбежал на улицу, надеясь успеть на автобус. На остановке "
        "уже стояли люди. Автобус подошёл почти сразу, но водитель объявил объезд, "
        "ехать дольше обычного. Я сел у окна и попытался успокоиться: это всего лишь "
        "тест, а не проверка нервов. По дороге вспомнил, что забыл дома зарядку, и "
        "это, блять, окончательно испортило настроение. Вечером решил, что такие "
        "мелкие неприятности не стоят внимания, и записал текст только чтобы "
        "проверить, как цензура реагирует на одно матерное слово в большом объёме "
        "нейтрального текста."
    )
    result = tm.assess(long_text)
    assert result["verdict"] == "rejected"
    assert "toxicity" in {v["type"] for v in result["violations"]}


@needs_weights
def test_lexicon_does_not_false_positive_on_legit_words():
    for text in [
        "Вчера читал учебник по истории",
        "Купили новую мебель в гостиную",
        "Права потребителя защищены законом",
        "Народная мудрость гласит",
        "Класс, отлично получилось",
        "Короче, договорились на завтра",
        "Потребитель покупает мебель и учебники",
    ]:
        result = tm.assess(text)
        assert result["verdict"] == "pass", (text, result["summary"])


@needs_weights
def test_pin_word_is_not_profanity():
    """Доменное «пин» в токсичных датасетах — сленг; заголовки про пины
    должны проходить модерацию."""
    for text in [
        "Скрываемый пин",
        "Мой первый пин",
        "Красивый пин с видео",
        "Подборка пинов",
        "пинборд",
    ]:
        result = tm.assess(text)
        assert result["verdict"] == "pass", (text, result["summary"])
        assert result["toxicity"]["toxic"] < 0.5, (text, result["toxicity"])

    # настоящее оскорбление рядом с «пин» по-прежнему ловится
    mixed = tm.assess("Скрываемый пин, иди нахуй")
    assert mixed["verdict"] == "rejected"
    assert mixed["toxicity"]["toxic"] >= 0.75


@needs_weights
def test_spam_and_phishing_urls_rejected():
    spam = tm.assess(
        "Поздравляем! Вы выиграли 1 000 000 рублей, перейдите по ссылке http://priz-24.ru"
    )
    assert spam["verdict"] == "rejected"
    assert "spam" in {v["type"] for v in spam["violations"]}
    assert spam["reportReason"] == "spam"

    phish = tm.assess("Заберите приз: http://sberbank-online24.ru/login/verify-account")
    assert "phishing" in {v["type"] for v in phish["violations"]}

    legit = tm.assess("Смотрите какая красота https://sberbank.ru/ru/person")
    assert legit["verdict"] == "pass"


@needs_weights
def test_legitimate_links_not_flagged():
    """Модель сама по себе помечает dzen.ru/youtu.be/i.pinimg.com и
    сбербанк.рф; доверенные хосты и структурные признаки обязаны
    пропускать обычные ссылки."""
    for url in [
        "https://dzen.ru/a/abc123",
        "https://disk.yandex.ru/i/abc123",
        "https://i.pinimg.com/736x/aa/bb/cc/aabbcc.jpg",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://sun1-19.userapi.com/impg/abc/def.jpg?size=1080x1080",
        "https://photos.app.goo.gl/abc123",
        "https://tass.ru/obschestvo/12345678",
        "https://my-site.ru/catalog/divany",
        "https://сбербанк.рф/",
        "https://gosuslugi.ru/",
    ]:
        result = tm.assess(f"Смотрите какая красота: {url}")
        assert result["verdict"] == "pass", (url, result["summary"])


@needs_weights
def test_cyrillic_domain_normalized_to_punycode():
    result = tm.assess("Перейдите http://сбербанк-онлайн.рф/войти")
    urls = result["phishing"]["urls"]
    assert urls and urls[0]["normalized"].startswith("http://xn--")
    assert "phishing" in {v["type"] for v in result["violations"]}


def test_disabled_models_pass_everything(monkeypatch):
    monkeypatch.setattr(tm.weights, "weights_present", lambda: False)
    result = tm.assess("Иди нахуй, тварь")
    assert result["verdict"] == "pass" and result["skipped"] is True


# --- пайплайн пина -------------------------------------------------------


@needs_weights
def test_pin_with_profanity_rejected_by_text_step(client, user, no_inline, monkeypatch):
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    pin = upload(user, content=PNG, title="Иди нахуй, тварь").json()["pin"]
    assert pin["status"] == "processing"
    _drain()

    row = db("select status, is_hidden, processing_error from pins where id = ?", (pin["id"],))[0]
    assert row["status"] == "rejected" and row["is_hidden"] == 1
    assert "текстовой модерацией" in row["processing_error"]

    reports = db(
        "select * from reports where target_id = ? and auto_review = 1", (pin["id"],)
    )
    assert len(reports) == 1 and reports[0]["reason"] == "offensive"
    assert "текстовая модерация" in reports[0]["detail"]

    track = client.get(
        f"/api/pins/{pin['id']}/processing", cookies=user["cookies"]
    ).json()
    steps = {s["step"]: s for s in track["steps"]}
    assert steps["moderation_text"]["status"] == "failed"
    detail = steps["moderation_text"]["detail"]
    assert detail["violations"] and detail["toxicity"]["toxic"] >= 0.75
    assert steps["embeddings"]["status"] == "skipped"


@needs_weights
def test_pin_with_phishing_link_rejected(client, user, no_inline, monkeypatch):
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    pin = upload(
        user,
        content=PNG,
        title="Светлая кухня",
        description="Подробности тут: http://sberbank-online24.ru/login/verify-account",
    ).json()["pin"]
    _drain()
    row = db("select status, processing_error from pins where id = ?", (pin["id"],))[0]
    assert row["status"] == "rejected"
    assert "фишинговая ссылка" in row["processing_error"]
    reports = db(
        "select reason from reports where target_id = ? and auto_review = 1", (pin["id"],)
    )
    assert reports and reports[0]["reason"] == "spam"


@needs_weights
def test_clean_pin_passes_text_step(client, user, no_inline, monkeypatch):
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    pin = upload(
        user,
        content=PNG,
        title="Светлая кухня",
        description="Деревянные фасады и много света",
    ).json()["pin"]
    _drain()
    assert db("select status from pins where id = ?", (pin["id"],))[0]["status"] == "published"
    track = client.get(
        f"/api/pins/{pin['id']}/processing", cookies=user["cookies"]
    ).json()
    steps = {s["step"]: s for s in track["steps"]}
    assert steps["moderation_text"]["status"] == "done"
    assert steps["moderation_text"]["detail"]["verdict"] == "pass"


@needs_weights
def test_text_inference_error_fails_pin(client, user, no_inline, monkeypatch):
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    monkeypatch.setattr(
        processing.local_text_moderation,
        "assess",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("модель упала")),
    )
    pin = upload(user, content=PNG, title="Тест").json()["pin"]
    _drain()
    row = db("select status, processing_error from pins where id = ?", (pin["id"],))[0]
    assert row["status"] == "failed"
    assert "модель упала" in row["processing_error"]


# --- комментарии ---------------------------------------------------------


@needs_weights
def test_comments_block_profanity_spam_and_phishing(client, user):
    pin = upload(user, content=PNG).json()["pin"]

    bad = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Иди нахуй, тварь"},
        cookies=user["cookies"],
    )
    assert bad.status_code == 400
    assert "Комментарий отклонён" in bad.json()["detail"]

    phish = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Заберите приз: http://sberbank-online24.ru/login/verify-account"},
        cookies=user["cookies"],
    )
    assert phish.status_code == 400
    assert "Комментарий отклонён" in phish.json()["detail"]

    ok = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Красивый интерьер, спасибо!"},
        cookies=user["cookies"],
    )
    assert ok.status_code == 200
    listed = client.get(f"/api/pin/{pin['id']}/comments").json()["comments"]
    assert [c["text"] for c in listed] == ["Красивый интерьер, спасибо!"]


def test_comment_moderation_error_is_fail_open(client, user, monkeypatch):
    pin = upload(user, content=PNG).json()["pin"]
    monkeypatch.setattr(
        "backend.social.local_text_moderation.assess",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("сбой")),
    )
    res = client.post(
        f"/api/pin/{pin['id']}/comments",
        json={"text": "Обычный комментарий"},
        cookies=user["cookies"],
    )
    assert res.status_code == 200
