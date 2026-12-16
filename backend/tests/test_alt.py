# Alt-описание больше не генерируется: Nemotron убран из цепочки публикации,
# карточка живёт на заголовке пина при пустом alt (фолбэк есть в клиентах).
# Этот файл — регрессионный остаток прежнего генератора alt: проверяем, что
# обработка пина alt не трогает и карточка отдаёт поле пустым.

from backend.db import connection
from backend import pins

from conftest import PNG, upload


def _pin_row(pin_id):
    with connection() as conn:
        return dict(pins.row_by_id(conn, pin_id))


def test_alt_stays_empty_after_processing(client, user):
    pin_id = upload(user, content=PNG).json()["pin"]["id"]  # inline-обработка
    assert _pin_row(pin_id)["alt"] == ""
    assert client.get(f"/api/pin/{pin_id}").json()["alt"] == ""

    # правка текста alt не трогает (и не должна — генератора нет)
    client.patch(
        f"/api/pins/{pin_id}", json={"title": "Новое название"}, cookies=user["cookies"]
    )
    assert _pin_row(pin_id)["alt"] == ""


def test_cards_include_alt_field(client, user):
    pin_id = upload(user, content=PNG).json()["pin"]["id"]
    card = client.get(f"/api/pin/{pin_id}").json()
    assert card["alt"] == ""
    assert card["status"] == "published"
