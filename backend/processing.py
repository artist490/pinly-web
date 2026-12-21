# Оркестратор отложенной публикации пина (docs/pin-processing-plan.md).
#
# Один проход process_pin вместо трёх независимых задач: шаги обработки
# идут по порядку, каждый пишет строку в pin_processing_steps, и только
# после цензуры пин становится публичным. Внешних вызовов в цепочке нет:
# цензура — локальные NSFW- и текстовый классификаторы, векторизация —
# локальный ruCLIP (или EMBED_API, если так настроен бэкенд эмбеддингов).
#
# Шаги:
#   prepare          — выполнен синхронно при загрузке (normalize/постер),
#                      строка создаётся в pins.create_* сразу в done;
#   moderation_local — гейт по картинке: nsfw >= THRESHOLD → rejected,
#                      серая зона → needs_review, модели нет → skipped
#                      (публикация дальше), ошибка инференса → failed
#                      (fail-closed, retry владельца);
#   moderation_text  — гейт по тексту пина: мат/оскорбления, спам, фишинг
#                      в ссылках → rejected + жалоба auto_review в админку;
#                      весов нет → skipped; ошибка → failed (fail-closed);
#   embeddings       — не гейтит: vectors для поиска/похожих. Упал — пин
#                      публикуется без векторов, шаг помечается failed.
#
# Терминальные статусы (published/rejected/needs_review) повторный проход
# не двигает: их меняет только человек (админ/апелляция). failed чинит
# retry-эндпоинт владельца.

import asyncio
import json
import logging
import os
import time
import uuid

from . import autoreview, live, local_moderation, local_text_moderation, notifications, pins, ram_tagger, wbchat
from .db import connection

log = logging.getLogger("pinly.processing")

THRESHOLD = float(os.environ.get("LOCAL_MODERATION_THRESHOLD", "0.5"))
REVIEW_THRESHOLD = float(os.environ.get("LOCAL_MODERATION_REVIEW_THRESHOLD", "0.35"))

STEPS = ("prepare", "moderation_local", "moderation_text", "tags", "embeddings")


def _ms(value: float | None) -> int | None:
    return int(value * 1000) if value else None


def status_payload(conn, pin_id: str) -> dict | None:
    """Состояние обработки для трекера владельца: статус пина + шаги."""
    row = pins.row_by_id(conn, pin_id)
    if row is None:
        return None
    steps = []
    for step_row in conn.execute(
        "select * from pin_processing_steps where pin_id = ? "
        "order by case step when 'prepare' then 1 when 'moderation_local' then 2 "
        "when 'moderation_text' then 3 when 'tags' then 4 when 'embeddings' then 5 else 6 end",
        (pin_id,),
    ).fetchall():
        detail = None
        if step_row["detail"]:
            try:
                detail = json.loads(step_row["detail"])
            except ValueError:
                detail = {"raw": step_row["detail"]}
        steps.append(
            {
                "step": step_row["step"],
                "status": step_row["status"],
                "detail": detail,
                "attempts": step_row["attempts"],
                "startedAt": _ms(step_row["started_at"]),
                "finishedAt": _ms(step_row["finished_at"]),
            }
        )
    return {
        "status": pins.status_of(row),
        "error": (row["processing_error"] if "processing_error" in row.keys() else "") or None,
        "steps": steps,
    }


def _set_step(conn, pin_id: str, step: str, status: str, detail: dict | None = None, *, start: bool = False, finish: bool = False) -> None:
    now = time.time()
    sets = ["status = ?"]
    args: list = [status]
    if detail is not None:
        sets.append("detail = ?")
        args.append(json.dumps(detail, ensure_ascii=False))
    if start:
        sets.append("started_at = ?")
        args.append(now)
        sets.append("attempts = attempts + 1")
    if finish:
        sets.append("finished_at = ?")
        args.append(now)
    args.append(pin_id)
    args.append(step)
    conn.execute(
        f"update pin_processing_steps set {', '.join(sets)} where pin_id = ? and step = ?",
        args,
    )


def _ensure_steps(conn, pin_id: str) -> None:
    """Пин без строк шагов (создан до включения гейта) — завести заново."""
    count = conn.execute(
        "select count(*) as c from pin_processing_steps where pin_id = ?", (pin_id,)
    ).fetchone()["c"]
    if not count:
        pins.reset_processing_steps(conn, pin_id)


async def _moderate(conn, pin_id: str) -> tuple[str, dict]:
    """Шаг цензуры. Возвращает (verdict, detail): pass|rejected|needs_review|failed."""
    if not local_moderation.enabled():
        return "pass", {"reason": "disabled"}
    images = await autoreview.slide_images(conn, pin_id)
    if not images:
        # классифицировать нечего: видео без постера или внешняя картинка
        # не скачалась. Блокировать такое время fail-closed — значит вешать
        # легитимные пины на инфраструктурной мелочи; постмодерация по
        # жалобам остаётся страховкой.
        return "pass", {"reason": "no_classifiable_image"}
    scores = []
    try:
        for name, mime, data in images:
            nsfw = autoreview._local_decide((mime, data))
            if nsfw is None:
                raise RuntimeError("локальная модель не вернула оценку")
            scores.append({"file": name, "nsfw": round(float(nsfw), 4)})
    except Exception as exc:
        log.exception("moderation failed for pin %s", pin_id)
        return "failed", {"error": str(exc)[:500], "scores": scores}
    worst = max(s["nsfw"] for s in scores)
    detail = {"scores": scores, "maxNsfw": worst, "threshold": THRESHOLD}
    if worst >= THRESHOLD:
        return "rejected", {**detail, "verdict": "rejected"}
    if REVIEW_THRESHOLD < worst:
        return "needs_review", {**detail, "verdict": "needs_review", "reviewThreshold": REVIEW_THRESHOLD}
    return "pass", detail


async def _moderate_text(conn, pin_id: str) -> tuple[str, dict]:
    """Текстовый гейт: мат/оскорбления, спам и фишинг-ссылки пина."""
    if not local_text_moderation.enabled():
        return "pass", {"reason": "disabled"}
    row = pins.row_by_id(conn, pin_id)
    if row is None:
        return "pass", {"reason": "pin gone"}
    tags: list = []
    try:
        tags = json.loads(row["tags"]) if row["tags"] else []
    except (TypeError, ValueError):
        tags = []
    parts = [
        row["title"] or "",
        row["description"] or "",
        " ".join(str(t) for t in tags),
        row["category"] or "",
    ]
    text = ". ".join(part for part in parts if part)
    # source_url картинки не передаём: хост уже проверен по allowlist
    # (images.ALLOWED_IMG_HOSTS). А вот page_url/canonical_url — пользовательская
    # ссылка, её проверяем на фишинг вместе с текстом.
    urls: list[str] = []
    if "canonical_url" in row.keys() and row["canonical_url"]:
        urls.append(row["canonical_url"])
    try:
        # инференс трёх маленьких ONNX-моделей уводим с event loop.
        assessment = await asyncio.to_thread(local_text_moderation.assess, text, urls or None)
    except Exception as exc:
        log.exception("text moderation failed for pin %s", pin_id)
        return "failed", {"error": str(exc)[:500]}
    if assessment.get("verdict") == "rejected":
        return "rejected", assessment
    return "pass", assessment


def _step_status(verdict: str, detail: dict) -> str:
    status = {"pass": "done", "rejected": "failed", "needs_review": "failed", "failed": "failed"}[
        verdict
    ]
    if verdict == "pass" and detail.get("reason"):
        return "skipped"
    return status


async def _embed(conn, pin_id: str) -> tuple[str, dict]:
    """Шаг векторизации; результат публикации не определяет."""
    if not pins.embeddings_enabled():
        return "skipped", {"reason": "disabled"}
    try:
        row = pins.row_by_id(conn, pin_id)
        if row is None:
            return "skipped", {"reason": "pin gone"}
        card = pins.pin_json(conn, row)
        await pins.vectorize(card)
        indexed = pins.vector_store.vector_of(pin_id) is not None
        if not indexed:
            return "failed", {"error": "векторы не построены"}
        return "done", {"indexed": True}
    except Exception as exc:
        log.exception("embeddings step failed for pin %s", pin_id)
        return "failed", {"error": str(exc)[:500]}


async def _autotags(conn, pin_id: str) -> tuple[str, dict]:
    """Шаг авто-тегирования (RAM++ int8, ONNX): не гейтит публикацию.

    Теги модели английские (словарь RAM++ — объекты/сцены/атрибуты). Локальный
    OPUS-MT-tiny на одиночных словах переводит ненадёжно («table» → «Таблица»,
    «bookshelf» → «книжный полeh»), поэтому канонические английские теги
    сохраняем как есть: поиск ищет по подстроке и их тоже находит.
    """
    if not ram_tagger.enabled():
        return "skipped", {"reason": "disabled"}
    try:
        row = pins.row_by_id(conn, pin_id)
        if row is None:
            return "skipped", {"reason": "pin gone"}
        images = await autoreview.slide_images(conn, pin_id)
        if not images:
            return "skipped", {"reason": "no_classifiable_image"}
        _name, _mime, data = images[0]
        try:
            existing = [str(t) for t in json.loads(row["tags"] or "[]")]
        except (TypeError, ValueError):
            existing = []
        free = max(0, pins.MAX_TAGS - len(existing))
        if free == 0:
            return "skipped", {"reason": "tags_full", "added": []}
        found = await asyncio.to_thread(ram_tagger.tag_image, data, min(free + 4, 12))
        seen = {t.strip().lower() for t in existing}
        added: list[str] = []
        for raw_tag, _prob in found:
            tag = raw_tag.strip()[: pins.MAX_TAG_LEN]
            if not tag or tag.lower() in seen:
                continue
            seen.add(tag.lower())
            added.append(tag)
            if len(existing) + len(added) >= pins.MAX_TAGS:
                break
        if added:
            merged = pins.clean_tags([*existing, *added])
            conn.execute(
                "update pins set tags = ? where id = ?",
                (json.dumps(merged, ensure_ascii=False), pin_id),
            )
        return "done", {
            "added": added,
            "candidates": [{"tag": tag, "score": round(prob, 4)} for tag, prob in found],
            "model": "ram-plus-int8",
        }
    except Exception as exc:
        log.exception("autotags step failed for pin %s", pin_id)
        return "failed", {"error": str(exc)[:500]}


def _report(conn, pin_id: str, detail_text: str, reason: str = "offensive") -> None:
    """Жалоба системы в существующую очередь админа (auto_review=1):
    админ решает, как раньше при авто-скрытии."""
    conn.execute(
        "insert into reports (id, reporter_id, target_type, target_id, reason,"
        " status, created_at, auto_review, detail) values (?, NULL, 'pin', ?, ?,"
        " 'open', ?, 1, ?)",
        (str(uuid.uuid4()), pin_id, reason, time.time(), detail_text),
    )


def _finish(
    pin_id: str,
    verdict: str,
    detail: dict,
    error: str = "",
    *,
    report_reason: str = "offensive",
    message: str = "",
    report_text: str = "",
) -> str | None:
    """Финальное решение одной транзакцией. Возвращает владельца для
    уведомления после коммита (live-события шлются вне транзакции)."""
    now = time.time()
    with connection() as conn:
        row = pins.row_by_id(conn, pin_id)
        if row is None:
            return None
        owner_id = row["user_id"]
        worst = detail.get("maxNsfw")
        if verdict == "rejected":
            summary = message or f"Отклонено цензурой: nsfw={worst}"
            conn.execute(
                "update pins set status = 'rejected', is_hidden = 1, processing_error = ? where id = ?",
                (summary, pin_id),
            )
            _report(conn, pin_id, report_text or f"локальная модерация: nsfw={worst}", report_reason)
        elif verdict == "needs_review":
            summary = message or f"Сомнительное содержание, нужна проверка модератора: nsfw={worst}"
            conn.execute(
                "update pins set status = 'needs_review', is_hidden = 1, processing_error = ? where id = ?",
                (summary, pin_id),
            )
            _report(
                conn,
                pin_id,
                report_text or f"локальная модерация (серая зона): nsfw={worst}",
                report_reason,
            )
        elif verdict == "failed":
            conn.execute(
                "update pins set status = 'failed', processing_error = ? where id = ?",
                (error or "обработка не справилась", pin_id),
            )
        else:
            conn.execute(
                "update pins set status = 'published', processing_error = '', "
                "published_at = coalesce(published_at, ?) where id = ?",
                (now, pin_id),
            )
    return owner_id


async def run_pin_processing(pin_id: str) -> None:
    """Полный проход по пину. Удаление пина на любом шаге — не ошибка:
    задача просто завершается, как прежние обработчики jobs."""
    try:
        with connection() as conn:
            row = pins.row_by_id(conn, pin_id)
            if row is None:
                return
            if pins.status_of(row) in ("published", "rejected", "needs_review"):
                return
            _ensure_steps(conn, pin_id)

        with connection() as conn:
            _set_step(conn, pin_id, "moderation_local", "running", start=True)
        # классификацию делаем на отдельном коротком соединении: _moderate
        # только читает, запись шага после неё — уже следующей транзакцией
        with connection() as conn:
            img_verdict, img_detail = await _moderate(conn, pin_id)
        with connection() as conn:
            _set_step(
                conn,
                pin_id,
                "moderation_local",
                _step_status(img_verdict, img_detail),
                img_detail,
                finish=True,
            )

        final_verdict, final_detail = img_verdict, img_detail
        final_source = "image"
        if img_verdict == "pass":
            with connection() as conn:
                _set_step(conn, pin_id, "moderation_text", "running", start=True)
            with connection() as conn:
                text_verdict, text_detail = await _moderate_text(conn, pin_id)
            with connection() as conn:
                _set_step(
                    conn,
                    pin_id,
                    "moderation_text",
                    _step_status(text_verdict, text_detail),
                    text_detail,
                    finish=True,
                )
            final_verdict, final_detail = text_verdict, text_detail
            final_source = "text"
        else:
            with connection() as conn:
                _set_step(
                    conn,
                    pin_id,
                    "moderation_text",
                    "skipped",
                    {"reason": "moderation verdict"},
                    finish=True,
                )

        if final_verdict == "pass":
            with connection() as conn:
                _set_step(conn, pin_id, "tags", "running", start=True)
            with connection() as conn:
                tags_status, tags_detail = await _autotags(conn, pin_id)
            with connection() as conn:
                _set_step(conn, pin_id, "tags", tags_status, tags_detail, finish=True)
        else:
            with connection() as conn:
                _set_step(
                    conn, pin_id, "tags", "skipped",
                    {"reason": "moderation verdict"}, finish=True,
                )

        if final_verdict == "pass":
            with connection() as conn:
                _set_step(conn, pin_id, "embeddings", "running", start=True)
            with connection() as conn:
                emb_status, emb_detail = await _embed(conn, pin_id)
            with connection() as conn:
                _set_step(conn, pin_id, "embeddings", emb_status, emb_detail, finish=True)
        else:
            with connection() as conn:
                _set_step(
                    conn, pin_id, "embeddings", "skipped",
                    {"reason": "moderation verdict"}, finish=True,
                )

        error = ""
        report_reason = "offensive"
        message = ""
        report_text = ""
        if final_verdict == "failed":
            if final_source == "text":
                error = final_detail.get("error") or "текстовая модерация не выполнилась"
            else:
                error = final_detail.get("error") or "цензура не выполнилась"
        elif final_verdict == "rejected":
            if final_source == "image":
                worst = final_detail.get("maxNsfw")
                message = f"Отклонено цензурой: nsfw={worst}"
                report_text = f"локальная модерация: nsfw={worst}"
            else:
                summary = str(final_detail.get("summary") or "нарушение правил текста")
                message = f"Отклонено текстовой модерацией: {summary}"
                report_text = f"текстовая модерация: {summary}"
                report_reason = str(final_detail.get("reportReason") or "spam")
        elif final_verdict == "needs_review":
            worst = final_detail.get("maxNsfw")
            message = f"Сомнительное содержание, нужна проверка модератора: nsfw={worst}"
            report_text = f"локальная модерация (серая зона): nsfw={worst}"

        owner_id = _finish(
            pin_id,
            final_verdict,
            final_detail,
            error,
            report_reason=report_reason,
            message=message,
            report_text=report_text,
        )
        if owner_id is None:
            return
        # снимок карточки в векторном индексе (векторизация шла до публикации
        # со статусом processing) догоняет финальный статус пина
        pins.sync_vector_snapshot(pin_id)
        if final_verdict == "pass":
            notifications.notify_pin_published(pin_id)
        elif final_verdict == "rejected":
            notifications.notify_pin_rejected(pin_id)
        # авто-модерация кладёт жалобу в очередь (см. _report) — владельцу
        # полезно узнать о ней сразу, а не при следующем /admin
        if final_verdict in ("rejected", "needs_review"):
            wbchat.notify_admins(
                f"Авто-модерация: пин {pin_id}\n{message or report_text or final_verdict}",
                {"inline_keyboard": [[{"text": "Открыть жалобы", "callback_data": "adm:reports"}]]},
            )
        live.publish(owner_id, "pins", pinId=pin_id)
    except Exception:
        # обработчик в jobs с ретраями — внешняя сетка безопасности; здесь
        # фиксируем состояние, чтобы владелец видел failed, а не вечный running
        log.exception("pin processing crashed for %s", pin_id)
        try:
            with connection() as conn:
                conn.execute(
                    "update pins set status = 'failed', processing_error = 'обработка прервалась' "
                    "where id = ? and status = 'processing'",
                    (pin_id,),
                )
                conn.execute(
                    "update pin_processing_steps set status = 'failed', finished_at = ? "
                    "where pin_id = ? and status = 'running'",
                    (time.time(), pin_id),
                )
            pins.sync_vector_snapshot(pin_id)
        except Exception:
            log.exception("could not mark pin %s failed", pin_id)
