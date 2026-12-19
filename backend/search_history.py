# -*- coding: utf-8 -*-
"""История поиска пользователя и агрегированный вектор вкуса.

Хранится в таблице search_history (миграция 0012): только для авторизованных,
по 50 последним записям на человека. Файлы изображений не сохраняются — для
фото-поиска хранится лишь вектор картинки. Если модель эмбеддингов выключена,
запись всё равно возможна, но без вектора (позже её не использует профиль).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time

from . import embeddings

MAX_ENTRIES = 50
DECAY_DAYS = 14.0
KIND_WEIGHTS = {"text": 1.0, "image": 1.2}
MAX_SHARE = 0.3
_SPACES_RE = re.compile(r"\s+")


def normalize_query(query: str | None) -> str:
    """Нормализация текста запроса: strip, нижний регистр, схлопывание пробелов."""
    return _SPACES_RE.sub(" ", (query or "").strip().lower())


def _quantized(vector: list[float]) -> str:
    return ",".join(f"{round(float(v), 3):.3f}" for v in vector)


def query_hash(kind: str, query: str | None, vector: list[float] | None = None) -> str:
    """sha256(kind + NUL + (нормализованный запрос или хэш квантованного вектора))."""
    if kind == "image":
        key = hashlib.sha256(_quantized(vector or []).encode("utf-8")).hexdigest()
    else:
        key = normalize_query(query)
    return hashlib.sha256(f"{kind}\0{key}".encode("utf-8")).hexdigest()


def _vector_json(vector: list[float] | None) -> str:
    if not vector:
        return ""
    return json.dumps([float(v) for v in vector], separators=(",", ":"))


def _parse_vector(raw: str) -> list[float] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, list) or not data:
        return None
    try:
        out = [float(v) for v in data]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in out):
        return None
    return out


def _trim(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute(
        "delete from search_history where user_id = ? and id not in ("
        "select id from search_history where user_id = ? "
        "order by last_used_at desc, id desc limit ?)",
        (user_id, user_id, MAX_ENTRIES),
    )


def record(
    conn: sqlite3.Connection,
    user_id: str,
    kind: str,
    query: str = "",
    vector: list[float] | None = None,
    category: str = "",
    model: str = "",
    dim: int = 0,
    now: float | None = None,
) -> int:
    """Записать запрос: повтор по (user_id, query_hash) увеличивает uses и
    обновляет last_used_at и вектор. Возвращает id записи."""
    ts = time.time() if now is None else float(now)
    normalized = normalize_query(query)
    vec_json = _vector_json(vector)
    qhash = query_hash(kind, query, vector)
    row = conn.execute(
        "select id from search_history where user_id = ? and query_hash = ?",
        (user_id, qhash),
    ).fetchone()
    if row is not None:
        conn.execute(
            "update search_history set uses = uses + 1, last_used_at = ?, "
            "query = ?, category = ?, vector = ?, model = ?, dim = ? where id = ?",
            (ts, normalized, category or "", vec_json, model or "", int(dim or 0), row["id"]),
        )
        entry_id = int(row["id"])
    else:
        cursor = conn.execute(
            "insert into search_history (user_id, kind, query, query_hash, category, "
            "vector, model, dim, uses, created_at, last_used_at) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (
                user_id,
                kind,
                normalized,
                qhash,
                category or "",
                vec_json,
                model or "",
                int(dim or 0),
                ts,
                ts,
            ),
        )
        entry_id = int(cursor.lastrowid)
    _trim(conn, user_id)
    return entry_id


def list_history(
    conn: sqlite3.Connection, user_id: str, limit: int = MAX_ENTRIES
) -> list[dict]:
    """Записи пользователя без векторов, свежие первыми."""
    limit = max(1, min(int(limit or MAX_ENTRIES), MAX_ENTRIES))
    rows = conn.execute(
        "select id, kind, query, category, uses, created_at, last_used_at "
        "from search_history where user_id = ? "
        "order by last_used_at desc, id desc limit ?",
        (user_id, limit),
    ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "kind": r["kind"],
            "query": r["query"],
            "category": r["category"],
            "createdAt": int((r["created_at"] or 0) * 1000),
            "lastUsedAt": int((r["last_used_at"] or 0) * 1000),
            "uses": int(r["uses"] or 1),
        }
        for r in rows
    ]


def remove_all(conn: sqlite3.Connection, user_id: str) -> int:
    cursor = conn.execute("delete from search_history where user_id = ?", (user_id,))
    return cursor.rowcount if cursor.rowcount > 0 else 0


def remove_one(conn: sqlite3.Connection, user_id: str, entry_id: int) -> int:
    """Удалить одну запись истории пользователя (чужую — нельзя)."""
    cursor = conn.execute(
        "delete from search_history where id = ? and user_id = ?",
        (int(entry_id), user_id),
    )
    return cursor.rowcount if cursor.rowcount > 0 else 0


def remove_user_rows(conn: sqlite3.Connection, user_id: str) -> int:
    """Удалить все строки пользователя (вызывается из erasure.erase_account)."""
    return remove_all(conn, user_id)


def purge_old(
    conn: sqlite3.Connection, days: int, now: float | None = None
) -> int:
    """Удалить записи старше days суток по last_used_at."""
    ts = time.time() if now is None else float(now)
    cutoff = ts - float(days) * 86400.0
    cursor = conn.execute(
        "delete from search_history where last_used_at < ?", (cutoff,)
    )
    return cursor.rowcount if cursor.rowcount > 0 else 0


def _unit(vector: list[float]) -> list[float] | None:
    norm = math.sqrt(sum(v * v for v in vector))
    if not norm or not math.isfinite(norm):
        return None
    return [v / norm for v in vector]


def build_profile(
    conn: sqlite3.Connection, user_id: str, now: float | None = None
) -> dict:
    """Агрегированный вектор истории: затухание exp(-age/14), вес по виду,
    вклад одной записи не больше 30% суммы, итог нормирован к единичной длине."""
    ts = time.time() if now is None else float(now)
    enabled = embeddings.embeddings_enabled()
    cur_model = embeddings.embed_model() if enabled else ""
    cur_dim = int(embeddings.embed_dimensions() or 0) if enabled else 0

    rows = conn.execute(
        "select kind, vector, model, dim, last_used_at from search_history "
        "where user_id = ? and vector <> '' order by last_used_at desc, id desc",
        (user_id,),
    ).fetchall()

    entries: list[dict] = []
    used_model = ""
    used_dim = 0
    for r in rows:
        vec = _parse_vector(r["vector"])
        if not vec:
            continue
        model = r["model"] or ""
        dim = int(r["dim"] or 0)
        if enabled:
            if model != cur_model or dim != cur_dim or len(vec) != cur_dim:
                continue
            used_model, used_dim = cur_model, cur_dim
        else:
            # без включённой модели ориентируемся на сохранённые model/dim:
            # несовместимые между собой записи в сумму не смешиваем
            if not model or dim <= 0 or len(vec) != dim:
                continue
            if not entries:
                used_model, used_dim = model, dim
            elif model != used_model or dim != used_dim:
                continue
        unit = _unit(vec)
        if unit is None:
            continue
        age_days = max(0.0, (ts - float(r["last_used_at"] or 0)) / 86400.0)
        weight = math.exp(-age_days / DECAY_DAYS) * KIND_WEIGHTS.get(r["kind"], 1.0)
        entries.append(
            {
                "vector": unit,
                "weight": weight,
                "last_used_at": float(r["last_used_at"] or 0),
            }
        )

    count = len(entries)
    if not entries:
        version = hashlib.sha1(b"0:0::0").hexdigest()[:16]
        return {
            "vector": None,
            "count": 0,
            "lastUsedAt": None,
            "model": None,
            "dim": 0,
            "version": version,
        }

    weights = [e["weight"] for e in entries]
    total = sum(weights)
    if total > 0:
        # ни одна запись не вносит больше 30% исходной суммы весов: один
        # повторяющийся запрос не вытесняет остальную историю
        cap = MAX_SHARE * total
        weights = [min(w, cap) for w in weights]

    dim = len(entries[0]["vector"])
    acc = [0.0] * dim
    for entry, weight in zip(entries, weights):
        for i, value in enumerate(entry["vector"]):
            acc[i] += value * weight
    unit = _unit(acc)
    max_last = max(e["last_used_at"] for e in entries)
    version = hashlib.sha1(
        f"{count}:{int(max_last * 1000)}:{used_model}:{used_dim}".encode()
    ).hexdigest()[:16]
    return {
        "vector": unit,
        "count": count,
        "lastUsedAt": int(max_last * 1000),
        "model": used_model or None,
        "dim": used_dim,
        "version": version,
    }
