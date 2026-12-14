# -*- coding: utf-8 -*-
"""Бэкап БД сервиса: sqlite3 Backup API + ротация последних копий.

    python -m backend.backup

Аккаунты, пины, борды, чаты — вся жизнь сервиса в одном файле
`.data/accounts.db`, и до сих пор копий не было ни одной. Backup API
копирует базу постранично и не блокирует живой сайт (в отличие от
`cp` на работающей базе, который может дать рваный файл).

Копии: `<PINLY_BACKUP_DIR|".data/backups">/accounts-<ГГГГММДД-ЧЧММ>.db`,
хранятся последние BACKUPS_TO_KEEP (7), более старые удаляются. Код
возврата 1 при ошибке — чтобы крон/планировщик сигналил, а не молчал.
"""

from __future__ import annotations

import datetime
import os
import sqlite3
import sys
from pathlib import Path

from .db import DB_PATH

BACKUPS_TO_KEEP = 7


def backup_dir() -> Path:
    override = os.environ.get("PINLY_BACKUP_DIR")
    return Path(override) if override else DB_PATH.parent / "backups"


def create(dest_dir: Path | None = None) -> Path:
    """Сделать копию БД и убрать лишние. Возвращает путь копии."""
    source = Path(DB_PATH)
    if not source.exists():
        raise FileNotFoundError(f"базы нет: {source}")
    target_dir = dest_dir if dest_dir is not None else backup_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    # с секундами: два прогона в одну минуту не перезаписывают друг друга
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = target_dir / f"accounts-{stamp}.db"

    # Без "with": context manager у sqlite3 не закрывает соединение, файл
    # остаётся залоченным и ротация на Windows не может удалить старые копии.
    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()

    _rotate(target_dir)
    return target


def _rotate(target_dir: Path) -> None:
    copies = sorted(target_dir.glob("accounts-*.db"))
    for old in copies[:-BACKUPS_TO_KEEP]:
        try:
            old.unlink()
        except OSError:
            pass  # занят другим процессом — не критично, уберётся в следующий раз


def main() -> int:
    try:
        target = create()
    except Exception as exc:
        print(f"бэкап не удался: {exc}", file=sys.stderr)
        return 1
    print(f"бэкап: {target} ({target.stat().st_size / 1048576:.1f} МБ)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
