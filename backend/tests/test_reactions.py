# Реакции «вдохновило» и «полезно»: счётчики, один голос на вид, чистка.

from fastapi.testclient import TestClient

from backend.app import app
from backend.db import connection
from conftest import upload


def react(client, user, pin_id, kind, method="PUT"):
    return client.request(method, f"/api/pin/{pin_id}/reactions/{kind}", cookies=user["cookies"])


def anonymous_get(pin_id):
    # отдельный клиент: общий клиент сессии держит cookie последнего вошедшего
    return TestClient(app).get(f"/api/pin/{pin_id}/reactions")


def test_reactions_require_login(client, user):
    pin_id = upload(user).json()["pin"]["id"]
    response = client.put(f"/api/pin/{pin_id}/reactions/inspired")
    assert response.status_code == 401


def test_unknown_kind_is_rejected(client, user):
    pin_id = upload(user).json()["pin"]["id"]
    assert react(client, user, pin_id, "love").status_code == 400
    assert react(client, user, pin_id, "love", method="DELETE").status_code == 400


def test_reaction_counts_once_per_person(client, user, register):
    pin_id = upload(user).json()["pin"]["id"]
    other = register()
    other_user = {"cookies": other.cookies}

    assert react(client, user, pin_id, "inspired").status_code == 204
    assert react(client, user, pin_id, "inspired").status_code == 204  # повтор не двоит
    assert react(client, other_user, pin_id, "inspired").status_code == 204
    assert react(client, user, pin_id, "useful").status_code == 204

    body = anonymous_get(pin_id).json()
    assert body == {"counts": {"inspired": 2, "useful": 1, "want": 0}, "mine": []}


def test_viewer_sees_own_reactions(client, user):
    pin_id = upload(user).json()["pin"]["id"]
    react(client, user, pin_id, "useful")

    body = client.get(f"/api/pin/{pin_id}/reactions", cookies=user["cookies"]).json()
    assert body["counts"] == {"inspired": 0, "useful": 1, "want": 0}
    assert body["mine"] == ["useful"]


def test_delete_takes_reaction_back(client, user):
    pin_id = upload(user).json()["pin"]["id"]
    react(client, user, pin_id, "inspired")
    assert react(client, user, pin_id, "inspired", method="DELETE").status_code == 204
    assert anonymous_get(pin_id).json()["counts"]["inspired"] == 0


def test_reactions_go_with_the_pin(client, user):
    pin_id = upload(user).json()["pin"]["id"]
    react(client, user, pin_id, "inspired")
    react(client, user, pin_id, "useful")

    assert client.delete(f"/api/pins/{pin_id}", cookies=user["cookies"]).status_code in (200, 204)
    with connection() as conn:
        left = conn.execute("select count(*) from pin_reactions where pin_id = ?", (pin_id,)).fetchone()[0]
    assert left == 0


def test_reaction_notifies_owner_once_and_not_self(client, user, register):
    pin_id = upload(user).json()["pin"]["id"]
    react(client, user, pin_id, "inspired")  # свою реакцию не уведомляем
    other = register()
    other_user = {"cookies": other.cookies}
    react(client, other_user, pin_id, "inspired")
    react(client, other_user, pin_id, "inspired")  # повтор — без нового уведомления
    react(client, other_user, pin_id, "useful")

    items = client.get("/api/notifications", cookies=user["cookies"]).json()["items"]
    # реакции от другого пользователя — по одному уведомлению на тип;
    # pin_published загрузки от системы в выборку реакций не входит
    reactions = [i for i in items if i["type"] in ("inspired", "useful")]
    types = sorted(i["type"] for i in reactions)
    assert types == ["inspired", "useful"]
    assert all(i["actor"]["id"] == other.json()["user"]["id"] for i in reactions)
