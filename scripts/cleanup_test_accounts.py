"""Разовая чистка: удалить аккаунты, созданные e2e-прогонами.

Критерий — адрес на домене @example.test: такие адреса не могут принадлежать
реальному человеку (RFC 2606 резервирует example.* под документацию и тесты),
и именно их создают Playwright-сценарии.

Удаление идёт штатным erasure.erase_account — тем же кодом, что работает для
кнопки «Удалить аккаунт»: он уносит пины, доски, файлы носителей и векторы.
Отдельно чистим события: у них нет FK на users, и строки тестовых визитов
иначе остались бы в сводке.

Запуск (серверы должны быть остановлены):
    python -m scripts.cleanup_test_accounts            # показать, что удалится
    python -m scripts.cleanup_test_accounts --apply    # удалить
"""

import sys

from backend import erasure
from backend.db import connection

TEST_DOMAIN = "@example.test"


def main(apply: bool) -> int:
    with connection() as conn:
        users = conn.execute(
            "select * from users where email like ?", (f"%{TEST_DOMAIN}",)
        ).fetchall()
        ids = [u["id"] for u in users]

        pins_total = conn.execute(
            "select count(*) c from pins p join users u on u.id = p.user_id "
            "where u.email like ?",
            (f"%{TEST_DOMAIN}",),
        ).fetchone()["c"]
        boards_total = conn.execute(
            "select count(*) c from boards b join users u on u.id = b.user_id "
            "where u.email like ?",
            (f"%{TEST_DOMAIN}",),
        ).fetchone()["c"]

        # События тестовых аккаунтов: user_id строкой, FK нет — считаем сами.
        events_total = 0
        if ids:
            placeholders = ",".join("?" * len(ids))
            events_total = conn.execute(
                f"select count(*) c from events where user_id in ({placeholders})", ids
            ).fetchone()["c"]

    print(f"тестовых аккаунтов: {len(users)}")
    print(f"  их пинов:   {pins_total}")
    print(f"  их досок:   {boards_total}")
    print(f"  их событий: {events_total}")

    # Реальные пользователи не должны попасть под чистку ни при каких условиях.
    real = [u for u in users if not str(u["email"]).endswith(TEST_DOMAIN)]
    if real:
        print("ОШИБКА: в выборку попали не тестовые адреса:", [u["email"] for u in real])
        return 2

    if not apply:
        print("\nэто предпросмотр. Повторите с --apply, чтобы удалить.")
        return 0

    for user in users:
        erasure.erase_account(user)

    with connection() as conn:
        if ids:
            placeholders = ",".join("?" * len(ids))
            conn.execute(f"delete from events where user_id in ({placeholders})", ids)
        conn.execute("delete from events where user_id is null and visitor like 'test-%'")
        # Счётчики частоты от тестовых прогонов: живут в своей таблице, к
        # аккаунтам не привязаны и в проде только мешают.
        conn.execute("delete from rate_limits")

    print("\nготово.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
