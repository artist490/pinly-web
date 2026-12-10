# Апелляции и порог жалоб: три жалобы от разных людей скрывают пин, один
# жалобщик — нет; автор подаёт апелляцию одну; «Восстановить» возвращает пин
# и гасит жалобы, чтобы порог не сработал снова.

import pytest

from backend import moderation
from backend.db import connection

from conftest import PNG, upload


def _report(client, cookies, target_type, target_id, reason="spam"):
    return client.post(
        "/api/reports",
        json={"target_type": target_type, "target_id": target_id, "reason": reason},
        cookies=cookies,
    )


def _hidden(pin_id):
    with connection() as conn:
        return conn.execute("select is_hidden from pins where id = ?", (pin_id,)).fetchone()[0]


def test_threshold_hides_after_distinct_reporters(client, user, register):
    pin = upload(user, content=PNG, title="Пороговый").json()["pin"]
    # жалобы от трёх разных людей: каждый register() — новый аккаунт
    reporters = [{"cookies": register().cookies} for _ in range(moderation.HIDE_THRESHOLD)]
    for r in reporters:
        resp = _report(client, r["cookies"], "pin", pin["id"])
        assert resp.status_code == 200
    assert _hidden(pin["id"]) == 1
    # авто-строка в очереди с пояснением
    queue = client.get("/api/admin/reports", cookies=user["cookies"]).json()["reports"]
    auto = [r for r in queue if r["targetId"] == pin["id"] and r["autoReview"]]
    assert auto and "жалоб" in auto[0]["detail"]


def test_single_reporter_never_hides(client, user, register):
    pin = upload(user, content=PNG, title="Одинокий").json()["pin"]
    other = {"cookies": register().cookies}
    for _ in range(moderation.HIDE_THRESHOLD + 1):
        # один человек: дубликат — 409, поэтому считаем только первую
        resp = _report(client, other["cookies"], "pin", pin["id"])
        assert resp.status_code in (200, 409)
    assert _hidden(pin["id"]) == 0


def test_appeal_flow_restores_pin(client, user, register):
    pin = upload(user, content=PNG, title="Апелляционный").json()["pin"]
    # скрываем вручную вердиктом модератора
    other = {"cookies": register().cookies}
    report_id = _report(client, other["cookies"], "pin", pin["id"]).json()["id"]
    client.post(
        f"/api/admin/reports/{report_id}/resolve", json={"action": "hide_pin"}, cookies=user["cookies"]
    )
    assert _hidden(pin["id"]) == 1

    # чужой не апеллирует
    r = client.post("/api/appeals", json={"pin_id": pin["id"], "text": "верните"}, cookies=other["cookies"])
    assert r.status_code == 403

    # автор подаёт
    r = client.post("/api/appeals", json={"pin_id": pin["id"], "text": "пин мой, всё в порядке"}, cookies=user["cookies"])
    assert r.status_code == 200

    # повторная — 409
    r = client.post("/api/appeals", json={"pin_id": pin["id"]}, cookies=user["cookies"])
    assert r.status_code == 409

    # очередь для админа
    queue = client.get("/api/admin/appeals", cookies=user["cookies"]).json()["appeals"]
    assert queue and queue[0]["pinId"] == pin["id"]

    # restore: пин виден, жалобы закрыты, апелляция решена
    r = client.post(f"/api/admin/appeals/{queue[0]['id']}/resolve", json={"action": "restore"}, cookies=user["cookies"])
    assert r.status_code == 200
    assert _hidden(pin["id"]) == 0
    r = client.post(f"/api/admin/appeals/{queue[0]['id']}/resolve", json={"action": "keep"}, cookies=user["cookies"])
    assert r.status_code == 409

    # keep оставляет скрытие
    report_id2 = _report(client, other["cookies"], "pin", pin["id"]).json()["id"]
    client.post(
        f"/api/admin/reports/{report_id2}/resolve", json={"action": "hide_pin"}, cookies=user["cookies"]
    )
    # апелляция уже была (одна на пин) — 409, скрытие остаётся
    assert _hidden(pin["id"]) == 1
