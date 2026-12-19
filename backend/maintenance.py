# -*- coding: utf-8 -*-
"""Обслуживание базы: чистка накопившегося мусора.

    python -m backend.maintenance

Замер на живой базе (14.12): events — 1330 строк и ни одной чистки,
email_codes — 234 строки, из них 233 старше суток (чистились только при
новом коде тому же адресу), password_resets накапливают так же. По одному
это мелочь, вместе — вечный рост БД.

`consent_log` не трогаем: это юридическое доказательство согласия, его
хранение не имеет срока. Запускать можно сколько угодно часто: рутина,
а не разовая починка — код возврата всегда 0, ошибки отдельных шагов
не мешают остальным.
"""

from __future__ import annotations

import logging
import os
import time

from .db import connection

log = logging.getLogger("pinly.maintenance")

# Ретенция событий продукта: аналитика старше этого не читается никем.
EVENTS_RETENTION_DAYS = int(os.environ.get("PINLY_EVENTS_RETENTION_DAYS", "90"))
# Коды подтверждения: потреблённый код не нужен уже через сутки; непотреблённый
# держим неделю на случай задержавшегося письма.
CODE_CONSUMED_DAYS = 1
CODE_ANY_DAYS = 7
# Ссылки восстановления: срок жизни ссылки и запас на разбор жалоб.
RESET_RETENTION_DAYS = 30
# История поиска: персональные данные, которым незачем жить вечно.
SEARCH_HISTORY_RETENTION_DAYS = int(
    os.environ.get("PINLY_SEARCH_HISTORY_RETENTION_DAYS", "90")
)

# (таблица, условие, параметр, описание) — единый список, чтобы сводка и
# выполнение не разъезжались.
_TASKS = (
    (
        "events",
        "ts < ?",
        lambda: (time.time() - EVENTS_RETENTION_DAYS * 86400,),
        f"события старше {EVENTS_RETENTION_DAYS} суток",
    ),
    (
        "email_codes",
        "(consumed_at is not null and consumed_at < ?) or (consumed_at is null and created_at < ?)",
        lambda: (
            time.time() - CODE_CONSUMED_DAYS * 86400,
            time.time() - CODE_ANY_DAYS * 86400,
        ),
        "коды подтверждения: потреблённые старше суток, остальные старше недели",
    ),
    (
        "password_resets",
        "(expires_at < ?) or (used_at is not null and used_at < ?) or (created_at < ?)",
        lambda: (
            time.time(),
            time.time() - RESET_RETENTION_DAYS * 86400,
            time.time() - RESET_RETENTION_DAYS * 86400,
        ),
        "ссылки восстановления: истёкшие, использованные и старше месяца",
    ),
    (
        "wbchat_link_codes",
        "(used_at is not null and used_at < ?) or (expires_at < ?)",
        lambda: (
            time.time() - CODE_CONSUMED_DAYS * 86400,
            time.time() - CODE_ANY_DAYS * 86400,
        ),
        "коды привязки WB Chat: использованные и истёкшие",
    ),
    (
        "wbchat_verifications",
        "(consumed_at is not null and consumed_at < ?) or (expires_at < ?)",
        lambda: (
            time.time() - CODE_CONSUMED_DAYS * 86400,
            time.time() - CODE_ANY_DAYS * 86400,
        ),
        "коды подтверждения почты через WB Chat: использованные и истёкшие",
    ),
    (
        "search_history",
        "last_used_at < ?",
        lambda: (time.time() - SEARCH_HISTORY_RETENTION_DAYS * 86400,),
        f"история поиска старше {SEARCH_HISTORY_RETENTION_DAYS} суток",
    ),
)


def run() -> dict:
    """Выполнить чистку. Возвращает сводку {таблица: удалено строк}."""
    report: dict[str, int] = {}
    with connection() as conn:
        for table, where, params, what in _TASKS:
            try:
                cursor = conn.execute(f"delete from {table} where {where}", params())
                report[table] = cursor.rowcount if cursor.rowcount > 0 else 0
                if report[table]:
                    log.info("maintenance: %s — удалено %d (%s)", table, report[table], what)
            except Exception:
                log.exception("maintenance: чистка %s не удалась", table)
                report[table] = -1
        # pragma optimize обновляет статистику планировщика после удалений;
        # VACUUM не делаем: он блокирует базу целиком, а выигрыш — проценты.
        conn.execute("pragma optimize")
    return report


def main() -> int:
    report = run()
    parts = ", ".join(f"{table}: {count}" for table, count in report.items())
    print(f"обслуживание завершено: {parts or 'нечего чистить'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
