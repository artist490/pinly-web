# Серверная нормализация картинок: что именно меняется по пути на диск.
#
# Проверяем не «функция вернула байты», а свойства результата, ради которых
# она написана: кадр не лежит на боку, метаданные не утекают, файл не больше
# витрины и не превращается в гигабайт памяти.

import io

import pytest
from PIL import Image

from backend import imageops, uploads
from backend.tests.conftest import PNG


def _jpeg(width: int = 900, height: int = 600, exif: bytes | None = None) -> bytes:
    """JPEG заданного размера; exif — готовый TIFF-блок EXIF, если нужен."""
    img = Image.new("RGB", (width, height), (47, 191, 155))
    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=92, exif=exif or b"")
    return buffer.getvalue()


def _exif_with_gps(orientation: int = 1) -> bytes:
    """TIFF-блок с Orientation и геометкой: ровно то, что не должно доехать."""
    exif = Image.Exif()
    exif[0x0112] = orientation  # Orientation
    exif[0x010F] = "PinlyPhone"  # Make
    exif[0x0110] = "Model X"  # Model
    # координаты — десятичные градусы: Pillow сам переводит их в рационалы IFD
    exif[0x8825] = {1: "N", 2: 55.7558, 3: "E", 4: 37.6173}  # GPSInfo
    return exif.tobytes()


def test_exif_orientation_is_applied_not_carried():
    """Телефон кладёт кадр боком и пишет Orientation=6: картинка должна
    приехать уже повёрнутой и без самой метки — иначе она снова встанет на бок
    после того, как мы снимем EXIF."""
    raw = _jpeg(900, 600, _exif_with_gps(orientation=6))
    payload, ext = imageops.normalize(raw, imageops.IMAGE_MAX_SIDE)
    assert ext == "jpg"

    with Image.open(io.BytesIO(payload)) as img:
        assert img.size == (600, 900), "кадр не повёрнут по Orientation"
        assert not img.getexif(), "EXIF переехал в результат"


def test_metadata_does_not_survive():
    raw = _jpeg(800, 800, _exif_with_gps())
    payload, _ = imageops.normalize(raw, imageops.IMAGE_MAX_SIDE)
    with Image.open(io.BytesIO(payload)) as img:
        exif = img.getexif()
        assert "PinlyPhone" not in str(exif)
        assert not exif.get(0x8825), "геометка осталась"


def test_side_is_capped_and_ratio_kept():
    payload, _ = imageops.normalize(_jpeg(4000, 3000), imageops.IMAGE_MAX_SIDE)
    with Image.open(io.BytesIO(payload)) as img:
        assert max(img.size) == imageops.IMAGE_MAX_SIDE
        assert img.size == (1600, 1200)


def test_small_image_is_not_upscaled():
    payload, _ = imageops.normalize(_jpeg(320, 240), imageops.IMAGE_MAX_SIDE)
    with Image.open(io.BytesIO(payload)) as img:
        assert img.size == (320, 240)


def test_png_stays_png_and_keeps_alpha():
    """PNG не гоняем в lossy-WebP: у него альфа и резкие края интерфейса."""
    img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    payload, ext = imageops.normalize(buffer.getvalue(), imageops.IMAGE_MAX_SIDE)
    assert ext == "png"
    with Image.open(io.BytesIO(payload)) as out:
        assert out.format == "PNG"
        assert out.mode in ("RGBA", "P")
        assert "transparency" in out.info or out.mode == "RGBA"


def test_photo_becomes_smaller_than_original():
    raw = _jpeg(3000, 2000)
    payload, _ = imageops.normalize(raw, imageops.IMAGE_MAX_SIDE)
    assert len(payload) < len(raw) / 3, "перекодирование не дало выигрыша"


def test_animated_webp_keeps_its_frames():
    """Гифкоподобный пин не должен превратиться в статичный первый кадр."""
    frame_a = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    frame_b = Image.new("RGBA", (64, 64), (0, 0, 255, 255))
    buffer = io.BytesIO()
    frame_a.save(
        buffer, "WEBP", save_all=True, append_images=[frame_b], duration=100, loop=0
    )
    payload, ext = imageops.normalize(buffer.getvalue(), imageops.IMAGE_MAX_SIDE)
    assert ext == "webp"
    with Image.open(io.BytesIO(payload)) as out:
        assert out.n_frames == 2, "анимация потерялась"


def test_pixel_bomb_is_rejected_without_loading():
    """30000x30000 распяли бы воркер на гигабайты: отказ должен приходить по
    заголовку PNG, до декодирования."""
    import struct
    import zlib

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    bomb = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 30000, 30000, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00"))
        + chunk(b"IEND", b"")
    )
    with pytest.raises(Exception) as error:
        imageops.normalize(bomb, imageops.IMAGE_MAX_SIDE)
    assert "megapixel" in str(error.value) or "unsupported" in str(error.value)


def test_magic_bytes_without_an_image_are_a_400_not_a_crash():
    """Сигнатура сошлась, а картинки за ней нет: отказ должен быть 400, а не
    500 и не падение воркера. Байты собираем через fromhex, чтобы литералы
    пикселей в этом файле оставались текстом."""
    jpeg_magic = bytes.fromhex("ffd8ff")
    for raw in (jpeg_magic + bytes(500), jpeg_magic + bytes.fromhex("e000104a464946") + bytes(range(200))):
        with pytest.raises(Exception) as error:
            imageops.normalize(raw, imageops.IMAGE_MAX_SIDE)
        assert getattr(error.value, "status_code", None) == 400


def test_truncated_jpeg_is_accepted_like_a_browser():
    """Обрезанный хвост — обычный случай плохой загрузки. Браузер рисует такую
    картинку, значит и мы её принимаем: на диск уйдёт перекодированный файл."""
    raw = _jpeg(800, 600)
    payload, ext = imageops.normalize(raw[: len(raw) // 2], imageops.IMAGE_MAX_SIDE)
    assert ext == "jpg"
    with Image.open(io.BytesIO(payload)) as img:
        assert img.size[0] == 800


def test_avatar_upload_is_jpeg_and_capped(user):
    """Аватар идёт другим маршрутом, чем пин: он обязан ужаться до 512 px."""
    response = user["client"].post(
        "/api/auth/avatar",
        files={"file": ("me.jpg", _jpeg(1200, 1200, _exif_with_gps()), "image/jpeg")},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    url = response.json()["user"]["avatarUrl"]
    assert url.endswith(".jpg"), url

    served = user["client"].get(url)
    assert served.status_code == 200
    with Image.open(io.BytesIO(served.content)) as img:
        assert img.size == (512, 512)
        assert not img.getexif(), "EXIF аватара доступен публично"


def test_pin_upload_is_normalized_on_disk(user):
    """Файл на диске — это результат нормализации, а не то, что прислали."""
    response = user["client"].post(
        "/api/pins",
        files=[("files", ("big.jpg", _jpeg(3000, 2000, _exif_with_gps()), "image/jpeg"))],
        data={"title": "Фото"},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    source = response.json()["pin"]["sourceUrl"]
    name = uploads.basename(source)
    with Image.open(uploads.location(name)) as img:
        assert img.size == (1600, 1067)
        assert not img.getexif()


def test_png_pin_keeps_png_name(user):
    """Расширение по-прежнему выводит сервер, просто теперь — из формата,
    которым сам и закодировал результат."""
    response = user["client"].post(
        "/api/pins",
        files=[("files", ("shot.png", PNG, "image/png"))],
        data={"title": "Скриншот"},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["pin"]["sourceUrl"].endswith(".png")


def test_browser_tolerated_png_is_accepted(user):
    """Ровно этот 1x1 PNG браузер рисует, а Pillow на нём падает с «broken data
    stream»: в e2e через него публикуется пин, и строгость бэкенда не должна
    быть выше браузерной. Регрессия ловилась живым смоуком, теперь — здесь."""
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
    )
    response = user["client"].post(
        "/api/pins",
        files=[("files", ("x.png", png, "image/png"))],
        data={"title": "Битый хвост"},
        cookies=user["cookies"],
    )
    assert response.status_code == 200, response.text
    name = uploads.basename(response.json()["pin"]["sourceUrl"])
    with Image.open(uploads.location(name)) as img:
        assert img.size == (1, 1)
