# Отложенная публикация (backend/processing.py): пин рождается невидимым,
# проходит локальную цензуру и векторизацию, публикуется только после
# вердикта. Сеть не трогается: классификатор подменяется.
#
# Большинство тестов выключают inline-режим jobs, чтобы видеть промежуточное
# состояние processing -> verdict, а не только итог после POST.

import asyncio
import sqlite3

import pytest

from backend import jobs, processing
from backend.db import DB_PATH, connection

from conftest import PNG, upload


def db(sql, params=()):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _pin_row(pin_id):
    return db(
        "select status, is_hidden, published_at, processing_error, file from pins where id = ?",
        (pin_id,),
    )[0]


def _drain():
    with connection() as conn:
        conn.execute("update jobs set run_at = 0 where status = 'queued'")
    return asyncio.run(jobs.run_pending())


@pytest.fixture
def no_inline(monkeypatch):
    monkeypatch.delenv("PINLY_JOBS_INLINE", raising=False)


@pytest.fixture
def moderation(monkeypatch):
    """Локальная модель-подмена: holder['nsfw'] — вероятность, которую
    вернёт классификатор; holder['calls'] считает проверки картинок."""
    holder = {"nsfw": 0.01, "calls": 0, "error": None}

    def fake_classify(_data):
        holder["calls"] += 1
        if holder["error"] is not None:
            raise holder["error"]
        return {"sfw": 1.0 - holder["nsfw"], "nsfw": holder["nsfw"]}

    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: True)
    monkeypatch.setattr(
        processing.local_moderation, "classify_image_bytes", fake_classify
    )
    return holder


def test_upload_processing_until_job_then_published(client, user, no_inline, monkeypatch):
    # цензуру от детерминируем независимо от того, скачаны ли веса в окружении
    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: False)
    pin = upload(user, content=PNG).json()["pin"]
    assert pin["status"] == "processing"
    assert pin["publishedAt"] is None
    row = _pin_row(pin["id"])
    assert row["status"] == "processing" and row["published_at"] is None

    # гость пина не видит ни в детали, ни файлом; владелец — видит и то и другое
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404
    assert client.get(pin["sourceUrl"]).status_code == 404
    own = client.get(f"/api/pin/{pin['id']}", cookies=user["cookies"])
    assert own.status_code == 200 and own.json()["status"] == "processing"
    assert client.get(pin["sourceUrl"], cookies=user["cookies"]).status_code == 200
    # в ленту не попадает
    listed = client.get("/api/user-pins?limit=20").json()["pins"]
    assert pin["id"] not in [p["id"] for p in listed]

    # трекер владельца: prepare готов, цензура в очереди
    track = client.get(
        f"/api/pins/{pin['id']}/processing", cookies=user["cookies"]
    ).json()
    steps = {s["step"]: s["status"] for s in track["steps"]}
    assert steps == {
        "prepare": "done",
        "moderation_local": "queued",
        "moderation_text": "queued",
        "ocr": "queued",
        "tags": "queued",
        "translate": "queued",
        "alt": "queued",
        "duplicates": "queued",
        "embeddings": "queued",
    }

    assert _drain() >= 1
    row = _pin_row(pin["id"])
    assert row["status"] == "published" and row["published_at"] is not None
    # модель выключена подменой выше — цензура skipped, публикация состоялась
    track = client.get(
        f"/api/pins/{pin['id']}/processing", cookies=user["cookies"]
    ).json()
    steps = {s["step"]: s["status"] for s in track["steps"]}
    assert steps["moderation_local"] == "skipped"
    # текст пина «Тест» чистый — текстовая модерация прошла
    assert steps["moderation_text"] in ("done", "skipped")
    assert client.get(f"/api/pin/{pin['id']}").status_code == 200
    assert client.get(pin["sourceUrl"]).status_code == 200

    # владельцу ушло системное уведомление о публикации
    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    assert any(
        i["type"] == "pin_published" and i["pin"] and i["pin"]["id"] == pin["id"]
        for i in items
    )


def test_processing_endpoints_are_owner_only(client, user, register, no_inline):
    pin = upload(user, content=PNG).json()["pin"]
    other = register()
    stranger = {"cookies": other.cookies}
    assert (
        client.get(f"/api/pins/{pin['id']}/processing", cookies=stranger["cookies"]).status_code
        == 404
    )
    assert client.get(f"/api/pins/{pin['id']}/processing").status_code == 401
    assert (
        client.post(
            f"/api/pins/{pin['id']}/retry-processing", cookies=stranger["cookies"]
        ).status_code
        == 404
    )

    # /api/my-pins: свой список видит все статусы, фильтр работает
    mine = client.get("/api/my-pins", cookies=user["cookies"]).json()["pins"]
    mine_ids = [p["id"] for p in mine]
    assert pin["id"] in mine_ids
    processing_only = client.get(
        "/api/my-pins?status=processing", cookies=user["cookies"]
    ).json()["pins"]
    assert pin["id"] in [p["id"] for p in processing_only]
    published_only = client.get(
        "/api/my-pins?status=published", cookies=user["cookies"]
    ).json()["pins"]
    assert pin["id"] not in [p["id"] for p in published_only]


def test_nsfw_rejected_and_appeal_restores(client, user, no_inline, moderation):
    moderation["nsfw"] = 0.93
    pin = upload(user, content=PNG).json()["pin"]
    _drain()
    row = _pin_row(pin["id"])
    assert row["status"] == "rejected"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404

    reports = db("select * from reports where target_id = ?", (pin["id"],))
    assert len(reports) == 1
    assert reports[0]["auto_review"] == 1
    assert reports[0]["reason"] == "offensive"
    assert "nsfw=0.93" in reports[0]["detail"]

    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    assert any(i["type"] == "pin_rejected" for i in items)

    # апелляция автора отклонённого пина работает, restore публикует
    appeal = client.post(
        "/api/appeals",
        json={"pin_id": pin["id"], "text": "это мой рисунок, не NSFW"},
        cookies=user["cookies"],
    )
    assert appeal.status_code == 200, appeal.text
    assert (
        client.post(
            f"/api/admin/appeals/{appeal.json()['id']}/resolve",
            json={"action": "restore"},
            cookies=user["cookies"],
        ).status_code
        == 200
    )
    assert _pin_row(pin["id"])["status"] == "published"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 200


def test_grey_zone_needs_review(client, user, no_inline, moderation):
    moderation["nsfw"] = 0.42  # между review-порогом и порогом отказа
    pin = upload(user, content=PNG).json()["pin"]
    _drain()
    assert _pin_row(pin["id"])["status"] == "needs_review"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404
    reports = db(
        "select * from reports where target_id = ? and auto_review = 1", (pin["id"],)
    )
    assert len(reports) == 1
    # админ отклоняет вердикт машины (dismiss) — пин публикуется
    assert (
        client.post(
            f"/api/admin/reports/{reports[0]['id']}/resolve",
            json={"action": "dismiss"},
            cookies=user["cookies"],
        ).status_code
        == 200
    )
    assert _pin_row(pin["id"])["status"] == "published"


def test_classifier_error_failed_then_retry(client, user, no_inline, moderation):
    moderation["error"] = RuntimeError("модель упала")
    pin = upload(user, content=PNG).json()["pin"]
    _drain()
    assert _pin_row(pin["id"])["status"] == "failed"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404

    # повтор при той же ошибке снова failed; починили модель — retry публикует
    retry = client.post(
        f"/api/pins/{pin['id']}/retry-processing", cookies=user["cookies"]
    )
    assert retry.status_code == 200
    assert retry.json()["status"] == "processing"
    _drain()
    assert _pin_row(pin["id"])["status"] == "failed"

    moderation["error"] = None
    moderation["nsfw"] = 0.01
    assert (
        client.post(
            f"/api/pins/{pin['id']}/retry-processing", cookies=user["cookies"]
        ).status_code
        == 200
    )
    _drain()
    assert _pin_row(pin["id"])["status"] == "published"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 200


def test_retry_rejected_when_not_failed(client, user, moderation):
    pin = upload(user, content=PNG).json()["pin"]  # inline: уже published
    assert pin["status"] == "published"
    assert (
        client.post(
            f"/api/pins/{pin['id']}/retry-processing", cookies=user["cookies"]
        ).status_code
        == 409
    )


def test_edit_returns_to_processing(client, user, no_inline, moderation):
    pin = upload(user, content=PNG).json()["pin"]
    _drain()
    first_published = _pin_row(pin["id"])["published_at"]
    assert first_published is not None

    edited = client.patch(
        f"/api/pins/{pin['id']}", json={"title": "Новое название"}, cookies=user["cookies"]
    )
    assert edited.json()["pin"]["status"] == "processing"
    assert client.get(f"/api/pin/{pin['id']}").status_code == 404

    _drain()
    row = _pin_row(pin["id"])
    assert row["status"] == "published"
    # дата первой публикации сохраняется — лента не скачет от правки
    assert row["published_at"] == first_published


def test_each_slide_is_moderated(client, user, no_inline, moderation):
    response = user["client"].post(
        "/api/pins",
        files=[
            ("files", ("a.png", PNG, "image/png")),
            ("files", ("b.png", PNG, "image/png")),
        ],
        data={"title": "Два слайда", "sizes": '[{"width":1,"height":1},{"width":1,"height":1}]'},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    _drain()
    assert moderation["calls"] >= 2
    assert _pin_row(response.json()["pin"]["id"])["status"] == "published"


def test_processing_disabled_publishes_immediately(user, monkeypatch):
    monkeypatch.setenv("PINLY_PROCESSING_ENABLED", "0")
    pin = upload(user, content=PNG).json()["pin"]  # inline-jobs в conftest
    assert pin["status"] == "published"
    assert pin["publishedAt"] is not None
    assert db("select * from pin_processing_steps where pin_id = ?", (pin["id"],)) == []


def test_delete_during_processing_drains_cleanly(client, user, no_inline):
    pin = upload(user, content=PNG).json()["pin"]
    assert client.delete(
        f"/api/pins/{pin['id']}", cookies=user["cookies"]
    ).status_code == 204
    _drain()
    with connection() as conn:
        left = conn.execute("select count(*) as c from jobs").fetchone()["c"]
    assert left == 0


def test_migration_0008_upgrades_old_pins_table():
    """Старая база без колонок status: миграция доводит таблицу и старые
    пины остаются опубликованными (published_at = created_at)."""
    from backend.migrations import MIGRATIONS

    migration = next(m for m in MIGRATIONS if m.version == "0008-pin-processing")
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "create table pins (id text primary key, user_id text, title text, created_at real)"
    )
    conn.execute("insert into pins values ('up-old', 'u1', 'Старый', 123.5)")
    for ddl in migration.statements:
        conn.execute(ddl)
    row = conn.execute(
        "select status, published_at from pins where id = 'up-old'"
    ).fetchone()
    assert row == ("published", 123.5)
    tables = {
        r[0]
        for r in conn.execute(
            "select name from sqlite_master where type = 'table'"
        ).fetchall()
    }
    assert "pin_processing_steps" in tables
    conn.close()


def test_chain_has_no_nemotron():
    # Внешняя модель в цепочке публикации отсутствует как зависимостей:
    # ни импорта, ни вызовов — только локальные шаги.
    assert not hasattr(processing, "nemotron")
    import backend.autoreview as autoreview

    assert not hasattr(autoreview, "nemotron_complete")
    assert not hasattr(autoreview, "review_pin")


def test_autotags_step_appends_ram_tags(client, user, monkeypatch):
    """Шаг tags: RAM++-теги дописываются после пользовательских, до MAX_TAGS."""
    monkeypatch.setattr(processing.ram_tagger, "enabled", lambda: True)
    monkeypatch.setattr(
        processing.ram_tagger,
        "tag_image",
        lambda data, limit=8: [("coffee", 0.93), ("table", 0.81), ("sky", 0.5)],
    )
    pin = upload(user, content=PNG, tags="утро").json()["pin"]
    track = client.get(
        f"/api/pins/{pin['id']}/processing", cookies=user["cookies"]
    ).json()
    steps = {s["step"]: s for s in track["steps"]}
    assert steps["tags"]["status"] == "done"
    assert steps["tags"]["detail"]["added"] == ["кофе", "стол", "небо"]
    fresh = client.get(f"/api/pin/{pin['id']}").json()
    assert fresh["tags"] == ["утро", "кофе", "стол", "небо"]
    # alt-шаг собирает подпись из уже локализованных тегов без новых весов
    assert steps["alt"]["status"] == "done"
    assert steps["alt"]["detail"]["alt"] == "Изображение: утро, кофе, стол, небо."
    assert fresh["alt"] == "Изображение: утро, кофе, стол, небо."
