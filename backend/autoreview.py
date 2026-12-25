# Локальная NSFW-цензура картинок пина (backend/local_moderation, int8-ONNX,
# офлайн). Исторически здесь жил второй эшелон через внешнюю VL-модель —
# из цепочки публикации он убран целиком (docs/pin-processing-plan.md):
# цензура не зависит от сети, ключа и чужого сервиса.
#
# Модуль больше не принимает вердиктов сам: он только читает картинку пина
# и считает вероятность nsfw. Применять результат (статус пина, жалоба в
# очередь админа) — задача оркестратора backend/processing.py.

import logging

from . import imgproxy, local_moderation, pins, uploads, video
from .db import connection

log = logging.getLogger("pinly.autoreview")


def autoreview_enabled() -> bool:
    """Цензура включена, есть ли локальная модель (веса на диске)."""
    return local_moderation.enabled()


def _local_image_bytes(conn, pin_id: str) -> tuple[str, bytes] | None:
    """Обложка локального пина как (mime, bytes). Внешние пины (ov-…)
    сюда не попадают — у них нет файла на диске."""
    row = pins.row_by_id(conn, pin_id)
    if row is None or not row["file"]:
        return None
    path = uploads.location(row["file"])
    if not path.exists():
        return None
    mime = uploads.media_type(row["file"])
    data = path.read_bytes()
    if not data:
        return None
    return mime, data


async def _remote_image_bytes(url: str) -> tuple[str, bytes] | None:
    """Внешняя картинка (source_url): модель не принимает ссылки — только
    данные, поэтому внешняя картинка скачивается и кодируется в base64."""
    try:
        file = await imgproxy.fetch_to_cache(url)
    except Exception:
        return None
    if not file.exists():
        return None
    kind = imgproxy.kind(file)
    mime = imgproxy.media_type(kind)
    data = file.read_bytes()
    if not data:
        return None
    return mime, data


def _local_decide(image_data: tuple[str, bytes] | None) -> float | None:
    """Вероятность nsfw локальным классификатором (только картинка). None —
    веса отсутствуют или инференс упал."""
    if not image_data or not local_moderation.enabled():
        return None
    _mime, data = image_data
    if not data:
        return None
    try:
        probs = local_moderation.classify_image_bytes(data)
    except Exception:
        log.exception("локальная модерация не сработала")
        return None
    if not probs:
        return None
    # классификатор бинарный: ключ 'nsfw' (или второй по списку класс)
    keys = list(probs)
    nsfw_key = "nsfw" if "nsfw" in probs else (keys[1] if len(keys) > 1 else keys[0])
    return float(probs.get(nsfw_key, 0.0))


async def slide_images(conn, pin_id: str) -> list[tuple[str, str, bytes]]:
    """Все картинки, которые смотрит цензура: обложка + каждый image-слайд
    + постеры видео, без дублей, в порядке пина. Возвращает (имя файла, mime,
    байты). Внешний пин (from-url) — одна скачанная обложка, имя в detail
    тогда URL, он в лог не печатается целиком."""
    row = pins.row_by_id(conn, pin_id)
    if row is None:
        return []
    source = row["source_url"] if "source_url" in row.keys() else None
    if source:
        remote = await _remote_image_bytes(source)
        return [(source, remote[0], remote[1])] if remote else []

    # ("file", имя) — обычный файл с диска; ("frames", файл видео) — кадры
    # из середины ролика, которые снимает video.extract_frames.
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()

    def push(name: str | None) -> None:
        if name and name not in seen:
            seen.add(name)
            entries.append(("file", name))

    push(row["file"] if not uploads.is_video(row["file"]) else None)
    slide_rows = conn.execute(
        "select kind, file, poster from pin_slides where pin_id = ? order by position",
        (pin_id,),
    ).fetchall()
    for slide in slide_rows:
        if slide["kind"] == "image":
            push(slide["file"])
        else:
            if slide["poster"]:
                push(slide["poster"])
            if slide["kind"] == "video" and slide["file"]:
                entries.append(("frames", slide["file"]))
    if not entries:
        # видео без постера и без кадров (нет ffmpeg): классифицировать
        # нечего — цензура шаг пропускает, а не блокирует легитимное видео
        # (см. processing.py)
        return []

    images: list[tuple[str, str, bytes]] = []
    for kind, name in entries:
        if kind == "frames":
            for index, data in enumerate(video.extract_frames(name)):
                if data:
                    images.append((f"{name}#frame{index + 1}", "image/jpeg", data))
            continue
        path = uploads.location(name)
        if not path.exists():
            continue
        data = path.read_bytes()
        if data:
            images.append((name, uploads.media_type(name), data))
    return images
