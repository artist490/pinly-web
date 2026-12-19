# -*- coding: utf-8 -*-
"""Быстрые победы: удаление одного запроса истории и «меньше такого»."""


def test_delete_one_history_entry(client, user):
    cookies = user["cookies"]
    client.post("/api/search/history", json={"kind": "text", "query": "первый"}, cookies=cookies)
    client.post("/api/search/history", json={"kind": "text", "query": "второй"}, cookies=cookies)
    items = client.get("/api/search/history", cookies=cookies).json()["items"]
    assert len(items) == 2
    target = items[0]["id"]
    assert client.delete(f"/api/search/history/{target}", cookies=cookies).status_code == 204
    left = client.get("/api/search/history", cookies=cookies).json()["items"]
    assert [i["id"] for i in left] == [items[1]["id"]]
    # без сессии удалить нельзя
    assert client.delete(f"/api/search/history/{left[0]['id']}").status_code == 401


def test_feed_feedback_less_hides_pin_in_profile(client, user):
    cookies = user["cookies"]
    pin_id = "up-test-pin-123"
    res = client.post(
        "/api/feed/feedback", json={"pinId": pin_id, "kind": "less"}, cookies=cookies
    )
    assert res.status_code == 204
    data = client.get("/api/taste/profile", cookies=cookies).json()
    assert pin_id in data["hideIds"]
    # без сессии — 401
    assert client.post("/api/feed/feedback", json={"pinId": pin_id}).status_code == 401
    # плохой kind / пустой pinId
    assert (
        client.post(
            "/api/feed/feedback", json={"pinId": pin_id, "kind": "more"}, cookies=cookies
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/feed/feedback", json={"pinId": "", "kind": "less"}, cookies=cookies
        ).status_code
        == 400
    )
