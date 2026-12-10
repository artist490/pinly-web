# Версионированные миграции: номер применяется один раз, повторный запуск —
# пустой, старая база без schema_migrations поднимается без ручных шагов.

import sqlite3

from backend import migrations
from backend.db import SCHEMA, init_db


def test_fresh_db_records_baseline():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    applied = migrations.apply_migrations(conn)
    assert migrations.MIGRATIONS[0].version in applied
    assert {"schema_migrations", "users"} <= {
        r["name"] for r in conn.execute("select name from sqlite_master where type='table'")
    }
    conn.close()


def test_second_run_is_noop():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    assert migrations.apply_migrations(conn)
    assert migrations.apply_migrations(conn) == []
    conn.close()


def test_legacy_db_without_versions(tmp_path):
    """Старая база: колонки уже есть, таблицы версий нет. Повторный alter
    падает («дубликат»), но номер всё равно записывается — запуск не ломается."""
    import os

    os.environ["PINLY_DATA_DIR"] = str(tmp_path)
    init_db()
    # сымитируем старую базу: сотрём историю версий
    from backend.db import DB_PATH, connection

    with connection() as conn:
        conn.execute("delete from schema_migrations")
    init_db()  # повторный запуск по старой базе
    with connection() as conn:
        versions = {
            r["version"] for r in conn.execute("select version from schema_migrations")
        }
    assert migrations.MIGRATIONS[0].version in versions
    assert DB_PATH.exists()
