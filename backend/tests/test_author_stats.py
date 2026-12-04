# Цифры автора по своим пинам. Главное — свои действия не считаются, а чужие
# считаются, и в ответе нет ни посетителей, ни рефереров.

from conftest import upload


def event(client, name, pin_id=None, cookies=None, **params):
    query = {"name": name, **({"pin": pin_id} if pin_id else {}), **params}
    client.post("/api/ev", params=query, **({"cookies": cookies} if cookies is not None else {}))


def stats(client, user, **params):
    return client.get("/api/ev/author", params=params, cookies=user["cookies"])


def test_author_stats_requires_login(client, user):
    assert client.get("/api/ev/author").status_code == 401


def test_author_stats_skips_own_actions(client, user):
    pin_id = upload(user, title="Мой").json()["pin"]["id"]
    event(client, "pin_view", pin_id, cookies=user["cookies"])
    event(client, "pin_save", pin_id, cookies=user["cookies"], board="b1")
    event(client, "slide_view", pin_id, cookies=user["cookies"], source="2")

    body = stats(client, user).json()
    assert body["totals"] == {"views": 0, "saves": 0, "slides": 0}


def test_author_stats_counts_foreign_actions(client, user):
    pin_id = upload(user, title="Мой").json()["pin"]["id"]
    event(client, "pin_view", pin_id)
    event(client, "pin_view", pin_id)
    event(client, "pin_save", pin_id, board="b1")
    event(client, "slide_view", pin_id, source="2")

    body = stats(client, user).json()
    assert body["totals"] == {"views": 2, "saves": 1, "slides": 1}
    row = next(p for p in body["pins"] if p["id"] == pin_id)
    assert (row["views"], row["saves"], row["slides"]) == (2, 1, 1)


def test_author_stats_lists_pins_without_events(client, user):
    """Пин без единого события тоже должен быть в списке с нулями."""
    pin_id = upload(user, title="Тихий").json()["pin"]["id"]
    body = stats(client, user).json()
    row = next(p for p in body["pins"] if p["id"] == pin_id)
    assert row["title"] == "Тихий"
    assert (row["views"], row["saves"], row["slides"]) == (0, 0, 0)


def test_author_stats_ignores_other_authors_pins(client, user, register):
    other = register(display_name="Чужой")
    stranger = {"client": client, "cookies": other.cookies}
    foreign_pin = upload(stranger, title="Чужой").json()["pin"]["id"]
    event(client, "pin_view", foreign_pin)

    body = stats(client, user).json()
    assert foreign_pin not in {p["id"] for p in body["pins"]}
    assert body["totals"]["views"] == 0


def test_author_stats_exposes_no_identifiers(client, user):
    pin_id = upload(user, title="Мой").json()["pin"]["id"]
    event(client, "pin_view", pin_id)

    response = stats(client, user)
    body = response.json()
    assert set(body) == {"days", "totals", "pins"}
    assert set(body["totals"]) == {"views", "saves", "slides"}
    assert set(body["pins"][0]) == {"id", "title", "views", "saves", "slides"}
    import re

    assert not re.search(r"\b[0-9a-f]{24}\b", response.text)
    assert "testclient" not in response.text


def test_author_stats_window_is_bounded(client, user):
    assert stats(client, user, days=100000).json()["days"] == 90
    assert stats(client, user, days=0).json()["days"] == 30
    assert stats(client, user, days=5).json()["days"] == 5
