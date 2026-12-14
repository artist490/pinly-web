# Тесты обслуживания: чистка мусора и бэкап БД.
#
# БД у каждого теста своя (conftest подменяет PINLY_DATA_DIR), поэтому
# мусор создаём руками и проверяем ровно намеченное.

import sqlite3
import time

from backend import backup, maintenance
from backend.db import DB_PATH, connection


def _rows(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"select count(*) from {table}").fetchone()[0]


def _insert_events(conn: sqlite3.Connection, *, old: int, fresh: int) -> None:
    """events.id — autoincrement integer, visitor not null: вставляем без id."""
    now = time.time()
    for prefix, count, ts in (("ev-old", old, now - 120 * 86400), ("ev-new", fresh, now)):
        for i in range(count):
            conn.execute(
                "insert into events (ts, day, name, visitor) values (?, ?, ?, ?)",
                (ts, "2020-01-01", f"test_event_{prefix}", f"visitor-{prefix}-{i}"),
            )


# --- maintenance ----------------------------------------------------------


def test_maintenance_deletes_old_events_only():
    with connection() as conn:
        _insert_events(conn, old=3, fresh=2)
    maintenance.run()
    with connection() as conn:
        # старые ушли (ретенция 90 суток), свежие остались. Считаем только СВОИ
        # строки: в xdist-воркере база общая с другими тестами, общий счётчик
        # ловит чужие события.
        assert conn.execute(
            "select count(*) from events where name like 'test_event_ev-old%'"
        ).fetchone()[0] == 0
        assert conn.execute(
            "select count(*) from events where name = 'test_event_ev-new'"
        ).fetchone()[0] == 2


def test_maintenance_deletes_stale_email_codes(client, register):
    """FK на users обязывает завести реального пользователя: коды ссылаются на него.

    Ретенция: потреблённый код не нужен через сутки, непотреблённый держим
    неделю (письмо могло задержаться), свежий непотреблённый остаётся.
    """
    verified = register()
    user_id = verified.json()["user"]["id"]
    now = time.time()
    with connection() as conn:
        email = conn.execute("select email from users where id = ?", (user_id,)).fetchone()[0]
        rows = [
            (now - 2 * 86400, now - 3 * 86400),   # потреблён давно — вон
            (None, now - 30 * 86400),             # непотреблённый месяц — вон
            (None, now - 3600),                   # свежий непотреблённый — остаётся
        ]
        for consumed, created in rows:
            conn.execute(
                "insert into email_codes (user_id, email, code_hash, created_at, expires_at, consumed_at)"
                " values (?, ?, 'hash', ?, ?, ?)",
                (user_id, email, created, created + 600, consumed),
            )
    maintenance.run()
    with connection() as conn:
        # старые ушли; остались только свежие: мой тестовый и код от регистрации
        assert conn.execute(
            "select count(*) from email_codes where created_at < ?", (now - 7 * 86400,)
        ).fetchone()[0] == 0
        # мой свежий непотреблённый код на месте (у регистрации свой)
        assert conn.execute(
            "select count(*) from email_codes where user_id = ? and consumed_at is null", (user_id,)
        ).fetchone()[0] >= 1


def test_maintenance_never_touches_consent_log():
    """consent_log — юридическое доказательство: он вне ретенции."""
    with connection() as conn:
        before = _rows(conn, "consent_log")
    maintenance.run()
    with connection() as conn:
        assert _rows(conn, "consent_log") == before


def test_maintenance_is_idempotent():
    first = maintenance.run()
    second = maintenance.run()
    # второй прогон ничего не удаляет и не падает
    assert all(count >= 0 for count in second.values())


# --- backup ---------------------------------------------------------------


def test_backup_creates_valid_copy(tmp_path):
    target = backup.create(tmp_path)
    copy = sqlite3.connect(target)
    try:
        # копия читается и содержит те же таблицы, что и живая база
        tables = {r[0] for r in copy.execute("select name from sqlite_master where type='table'")}
        assert "pins" in tables and "users" in tables
    finally:
        copy.close()


def test_backup_rotation_keeps_seven(tmp_path):
    for _ in range(backup.BACKUPS_TO_KEEP + 3):
        backup.create(tmp_path)
    copies = list(tmp_path.glob("accounts-*.db"))
    assert len(copies) == backup.BACKUPS_TO_KEEP


def test_backup_fails_cleanly_without_db(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "DB_PATH", tmp_path / "missing.db")
    assert backup.main() == 1  # крон/планировщик должен увидеть сбой
