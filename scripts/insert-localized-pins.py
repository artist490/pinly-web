# -*- coding: utf-8 -*-
"""Регистрирует скачанную локальную базу картинок как пины в таблице pins.

Читает .cache/localized-manifest.json (url -> {upId,file,title,category,...}),
и для каждой записи с file:
  - вставляет владельца (пользователь "Pinly Контент", фиксированный uuid),
    если такого ещё нет;
  - вставляет pins-строку: id=upId, file=<32hex>.ext, source_url NULL
    (значит card.sourceUrl = /api/uploads/<file>), is_hidden=0;
  - вставляет pin_slides-строку (kind=image) для корректного рендера карточки;
  - пропускает уже существующие upId (INSERT OR IGNORE) — повторный запуск
    ничего не дублирует и не пересчитывает.

Идемпотентен: manifest хранит тот же upId для того же sourceUrl, а INSERT OR
IGNORE не трогает существующие строки. Слайды не каскадируют по пину здесь.

После этого `python -m backend.index_vectors --images` встроит новые пины как
обычные загрузки (pin_image_bytes видит sourceUrl=/api/uploads/...).

Использование:
    python scripts/insert-localized-pins.py
"""

import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.db import connection  # noqa: E402
MANIFEST = ROOT / ".cache" / "localized-manifest.json"
UPLOADS_DIR = ROOT / ".data" / "uploads"

OWNER_ID = "9b6f7c1e-3a8d-4f2b-9c1e-5d6a7b8c9d0e"  # "Pinly Контент"
OWNER_EMAIL = "pinly-content@local"
OWNER_NAME = "Pinly Контент"


def ensure_owner(conn) -> str:
    # password_hash в users NOT NULL — нового владельца без пароля не создать.
    # Лента показывает все пины БД независимо от владельца, берём реального юзера.
    row = conn.execute("select id from users where password_hash is not null limit 1").fetchone()
    if row:
        return row[0]
    raise RuntimeError("в users нет ни одного пользователя с password_hash")


def main() -> int:
    if not MANIFEST.exists():
        print("нет манифеста:", MANIFEST)
        return 1
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = [v for v in manifest.values() if v.get("file")]
    if not entries:
        print("в манифесте нет скачанных файлов")
        return 0

    with connection() as conn:
        conn.row_factory = None
        owner = ensure_owner(conn)
        conn.commit()

        new_pins = 0
        already = 0
        bad_file = 0
        for e in entries:
            name = e["file"]
            path = UPLOADS_DIR / name
            if not path.exists():
                bad_file += 1
                continue
            # дедуп по file: один файл картинки = один пин (защита от дублей,
            # если у одного файла оказалось несколько upId в манифесте)
            dup_file = conn.execute("select 1 from pins where file = ?", (name,)).fetchone()
            if dup_file:
                already += 1
                continue
            pin_id = e["upId"]
            exists = conn.execute("select 1 from pins where id = ?", (pin_id,)).fetchone()
            if exists:
                already += 1
                continue
            title = (str(e.get("title") or "")).strip()[:120] or "Без названия"
            desc = (str(e.get("description") or "")).strip()[:2000]
            category = (str(e.get("category") or "")).strip()[:40]
            tags = str(e.get("tags") or "[]")
            width = max(1, int(e.get("width") or 0) or 800)
            height = max(1, int(e.get("height") or 0) or 1200)
            conn.execute(
                "insert or ignore into pins (id, user_id, title, description, category, tags, "
                "width, height, file, is_hidden, created_at) values (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (pin_id, owner, title, desc, category, tags, width, height, name, time.time()),
            )
            slide_id = f"sl-{uuid.uuid4().hex}"
            conn.execute(
                "insert or ignore into pin_slides (id, pin_id, position, kind, file, width, height, duration_ms, poster) "
                "values (?, ?, 0, 'image', ?, ?, ?, 0, '')",
                (slide_id, pin_id, name, width, height),
            )
            new_pins += 1
        conn.commit()
        total = conn.execute("select count(*) c from pins").fetchone()[0]
        print(
            f"вставлено пинов: {new_pins}, уже было: {already}, без файла: {bad_file}, "
            f"всего пинов в БД теперь: {total}"
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())