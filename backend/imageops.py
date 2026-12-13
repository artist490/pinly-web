# Серверная нормализация картинок: встаёт на бок, режется по длинной стороне
# и теряет метаданные — до того, как файл попадёт на диск.
#
# Зачем на сервере, а не в браузере: клиенту верить нельзя. EXIF с геометкой
# уезжал бы в публичный /api/uploads/<uuid> вместе с исходником, а телефонное
# фото на 4000 px занимает в четыре раза больше, чем нужно витрине.
#
# Почему метаданные уходят сами: Pillow пишет EXIF/XMP только если их передать
# явно. Мы не передаём — значит GPS, модель камеры и серийник не сохраняются.
#
# Формат сохраняем тот же, в котором пришло: og:image на этих же адресах
# разбирают мессенджеры, а Facebook до сих пор не принимает WebP в превью
# ссылок (JPEG/GIF/PNG), и подмена формата гасила бы карточки при шеринге.
# Основной выигрыш даёт не смена кодека, а ресайз: 4000 px -> 1600 px — это
# уже в шесть раз меньше пикселей. PNG остаётся PNG (альфа и резкие края
# интерфейса), WebP — WebP. Анимированный WebP пересохраняется покадрово,
# иначе пины с анимацией теряли бы движение.

import io

from fastapi import HTTPException
from PIL import Image, ImageFile, ImageOps, ImageSequence, UnidentifiedImageError

# Потолок пикселей: маленький PNG 30000x30000 разворачивается в гигабайты
# памяти. 40 Мпикс — это 8000x5000, с запасом больше любого телефонного снимка.
MAX_PIXELS = 40_000_000
# Витрина: аватар в списках — 48 px, в профиле — 160 px; 512 хватает на ретину.
AVATAR_MAX_SIDE = 512
# Страница пина рисует картинку шириной до 800 px, next/image даёт srcset до 2x.
IMAGE_MAX_SIDE = 1600
# 82 у WebP и 85 у JPEG — примерно одна и та же видимая планка качества.
WEBP_QUALITY = 82
JPEG_QUALITY = 85

# Пусть Pillow ругается сам на бомбы: иначе Image.open загрузит их молча.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
# Браузеры показывают картинки с битым хвостом (типичный случай — PNG,
# пересобранный вручную или обрезанный при копировании), а Pillow на них падает
# с «broken data stream». Нам важнее не оказаться строже браузера: результат всё
# равно перекодируется, так что на диск попадёт уже целый файл.
ImageFile.LOAD_TRUNCATED_IMAGES = True

_ALPHA_MODES = ("RGBA", "LA", "PA")


def _has_alpha(img: Image.Image) -> bool:
    if img.mode in _ALPHA_MODES:
        return True
    return img.mode == "P" and "transparency" in img.info


def _to_jpeg(img: Image.Image) -> bytes:
    if img.mode != "RGB":
        # JPEG не умеет альфу: прозрачное поле фото становится белым, а не
        # чёрным, как при наивном convert("RGB")
        if _has_alpha(img):
            backdrop = Image.new("RGB", img.size, (255, 255, 255))
            backdrop.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
            img = backdrop
        else:
            img = img.convert("RGB")
    buffer = io.BytesIO()
    # optimize + progressive: на фото дают 5-15% без потери качества
    img.save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    return buffer.getvalue()


def _to_webp(img: Image.Image) -> bytes:
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if _has_alpha(img) else "RGB")
    buffer = io.BytesIO()
    # method=4 — компромисс скорость/размер; 6 даёт на проценты меньше, но
    # втрое дольше, а это CPU воркера на каждый запрос.
    img.save(buffer, "WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


def _to_png(img: Image.Image) -> bytes:
    if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        img = img.convert("RGBA" if _has_alpha(img) else "RGB")
    buffer = io.BytesIO()
    img.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _animated_webp(img: Image.Image) -> bytes:
    """Кадры пересохраняются как есть: анимацию не режем и не масштабируем —
    зря потраченный CPU на редком типе дороже, чем пара десятков килобайт."""
    frames = [frame.convert("RGBA") for frame in ImageSequence.Iterator(img)]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        "WEBP",
        save_all=True,
        append_images=frames[1:],
        quality=WEBP_QUALITY,
        method=4,
        duration=img.info.get("duration", 100),
        loop=img.info.get("loop", 0),
    )
    return buffer.getvalue()


def normalize(content: bytes, max_side: int) -> tuple[bytes, str]:
    """Вернуть (байты, расширение) для сохранения на диск.

    Расширение — наше, из формата, которым реально закодировали результат, а
    не из того, что прислал клиент. Вызывающий получает готовые байты и имя
    файла; оригинал на диск не попадает никогда.
    """
    try:
        img = Image.open(io.BytesIO(content))
    except (UnidentifiedImageError, Image.DecompressionBombError):
        raise HTTPException(400, "unsupported file type (jpg/png/webp)")

    with img:
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(
                400, f"image too large ({img.width}x{img.height}, max 40 megapixels)"
            )
        try:
            if getattr(img, "is_animated", False):
                return _animated_webp(img), "webp"
            img.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise HTTPException(400, "could not read image")

        fmt = (img.format or "").upper()
        upright = ImageOps.exif_transpose(img)
        if upright is not None:
            img = upright
        # thumbnail меняет размер на месте и сам сохраняет пропорции — при
        # max_side больше текущего стороны он ничего не делает.
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        if fmt == "PNG":
            return _to_png(img), "png"
        if fmt == "WEBP":
            return _to_webp(img), "webp"
        return _to_jpeg(img), "jpg"
