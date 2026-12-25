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


def test_external_pin_metadata_columns_and_partial_unique_index(tmp_path):
    """Миграция «Сохранить по ссылке»: поля лицензии/канонического URL/pHash
    появляются один раз, а unique-индекс не мешает старым пинам с пустым
    canonical_url."""
    import os

    from backend.db import connection

    os.environ["PINLY_DATA_DIR"] = str(tmp_path)
    init_db()
    versions = [m.version for m in migrations.MIGRATIONS]
    assert "0013-feed-feedback" in versions
    assert "0014-social-layer" in versions
    with connection() as conn:
        columns = {row["name"] for row in conn.execute("pragma table_info(pins)")}
        assert {
            "license",
            "license_url",
            "canonical_url",
            "fetch_status",
            "fetched_at",
            "is_external",
            "phash",
        } <= columns
        indexes = {row["name"] for row in conn.execute("pragma index_list(pins)")}
        assert "pins_user_canonical_idx" in indexes
        assert "pins_phash_idx" in indexes


def test_search_history_table_and_indexes(tmp_path):
    """Миграция 0012: таблица истории поиска и индексы для дедупликации и
    свежей выборки."""
    import os

    from backend.db import connection

    os.environ["PINLY_DATA_DIR"] = str(tmp_path)
    init_db()
    versions = [m.version for m in migrations.MIGRATIONS]
    assert "0012-search-history" in versions
    assert "0013-feed-feedback" in versions
    assert "0014-social-layer" in versions
    with connection() as conn:
        tables = {row["name"] for row in conn.execute("select name from sqlite_master where type='table'")}
        assert "feed_feedback" in tables
        columns = {row["name"] for row in conn.execute("pragma table_info(search_history)")}
        assert {
            "id",
            "user_id",
            "kind",
            "query",
            "query_hash",
            "category",
            "vector",
            "model",
            "dim",
            "uses",
            "created_at",
            "last_used_at",
        } <= columns
        indexes = {row["name"] for row in conn.execute("pragma index_list(search_history)")}
        assert "search_history_user_hash_idx" in indexes
        assert "search_history_user_recent_idx" in indexes


def test_pin_translation_and_ocr_columns(tmp_path):
    """Миграции 0015/0016: колонки автоперевода и OCR-текста у пина."""
    import os

    from backend.db import connection

    os.environ["PINLY_DATA_DIR"] = str(tmp_path)
    init_db()
    versions = [m.version for m in migrations.MIGRATIONS]
    assert "0015-pin-translation" in versions
    assert "0016-ocr-text" in versions
    with connection() as conn:
        columns = {row["name"] for row in conn.execute("pragma table_info(pins)")}
    assert {"title_ru", "description_ru", "ocr_text"} <= columns
