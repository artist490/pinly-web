# Модерация видео по кадрам: video.extract_frames, добавление кадров в
# autoreview.slide_images и то, что processing._moderate реально их видит.
# Настоящий ffmpeg нужен только отдельному тесту — он пропускается, если
# программы нет в PATH.

import asyncio
import shutil
import sqlite3
import subprocess
import time
import uuid

import pytest

from backend import autoreview, processing, uploads, video
from backend.db import DB_PATH, connection

JPEG_POSTER = b"\xff\xd8\xff\xe0poster-bytes\xff\xd9"
FRAME_1 = b"\xff\xd8\xff\xe0frame-one\xff\xd9"
FRAME_2 = b"\xff\xd8\xff\xe0frame-two\xff\xd9"


def test_extract_frames_without_ffmpeg_returns_empty(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: None)
    called = []
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 2000})
    monkeypatch.setattr(video, "_run", lambda *a, **k: called.append((a, k)))
    assert video.extract_frames("clip.mp4") == []
    assert called == []


def test_extract_frames_unknown_duration_returns_empty(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    # probe возвращает {} без ffprobe или для битого файла
    monkeypatch.setattr(video, "probe", lambda _name: {})
    called = []
    monkeypatch.setattr(video, "_run", lambda *a, **k: called.append((a, k)))
    assert video.extract_frames("clip.mp4") == []
    assert called == []


def test_extract_frames_ffmpeg_error_returns_empty(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 2000})
    monkeypatch.setattr(
        video,
        "_run",
        lambda args, timeout_s: subprocess.CompletedProcess(
            args, 1, stdout=b"", stderr=b"ffmpeg failed"
        ),
    )
    assert video.extract_frames("clip.mp4") == []


def test_extract_frames_timeout_returns_empty(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 2000})
    monkeypatch.setattr(video, "_run", lambda args, timeout_s: None)
    assert video.extract_frames("clip.mp4") == []


def test_extract_frames_builds_mid_clip_calls_and_skips_failures(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 10_000})
    calls = []

    def fake_run(args, timeout_s):
        calls.append((args, timeout_s))
        # второй кадр «не снялся» — остальные должны вернуться
        if len(calls) == 2:
            return subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"err")
        frame = FRAME_1 if len(calls) == 1 else FRAME_2
        return subprocess.CompletedProcess(args, 0, stdout=frame, stderr=b"")

    monkeypatch.setattr(video, "_run", fake_run)
    frames = video.extract_frames("clip.mp4", count=4, max_width=320)

    # упавший второй кадр пропущен, остальные три вернулись
    assert frames == [FRAME_1, FRAME_2, FRAME_2]
    assert len(calls) == 4
    offsets = []
    for args, timeout_s in calls:
        assert isinstance(args, list), "shell=True запрещён: только список аргументов"
        assert args[0] == "ffmpeg"
        assert str(uploads.location("clip.mp4")) in args
        assert args[args.index("-f") + 1] == "image2pipe"
        assert args[args.index("-vcodec") + 1] == "mjpeg"
        assert args[-1] == "-"
        assert "-frames:v" in args and args[args.index("-frames:v") + 1] == "1"
        vf = args[args.index("-vf") + 1]
        assert vf.startswith("scale=320:")
        assert timeout_s > 0
        offsets.append(float(args[args.index("-ss") + 1]))

    # равномерно по середине ролика: 15%..85% от 10 секунд, без постера (0 с)
    assert offsets == pytest.approx([1.5, 3.833, 6.167, 8.5], abs=0.01)
    assert offsets == sorted(offsets)
    assert offsets[0] > 0


def test_extract_frames_single_frame_is_middle(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 4000})
    calls = []

    def fake_run(args, timeout_s):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=FRAME_1, stderr=b"")

    monkeypatch.setattr(video, "_run", fake_run)
    assert video.extract_frames("clip.mp4", count=1) == [FRAME_1]
    assert len(calls) == 1
    assert float(calls[0][calls[0].index("-ss") + 1]) == pytest.approx(2.0, abs=0.01)


def test_extract_frames_count_zero_returns_empty(monkeypatch):
    monkeypatch.setattr(video.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(video, "probe", lambda _name: {"durationMs": 2000})
    assert video.extract_frames("clip.mp4", count=0) == []


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg/ffprobe не установлены",
)
def test_extract_frames_real_ffmpeg_returns_jpegs(tmp_path):
    source = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x2fbf9b:s=320x240:d=2:r=10",
            "-pix_fmt", "yuv420p", str(source),
        ],
        check=True,
        timeout=60,
    )
    name = uploads.write(uploads.new_filename("mp4"), source.read_bytes())
    try:
        frames = video.extract_frames(name, count=3)
    finally:
        uploads.discard(name)
    assert len(frames) == 3
    for data in frames:
        assert data.startswith(b"\xff\xd8"), "кадр обязан быть JPEG"
        assert len(data) > 100


def _make_video_pin(user, *, status="published", poster=True):
    """Пин из одного видео-слайда: строки pins/pin_slides + заглушки в uploads."""
    video_name = uploads.new_filename("mp4")
    poster_name = uploads.new_filename("jpg") if poster else ""
    uploads.write(video_name, b"\x00\x00\x00\x18ftypmp42" + b"0" * 256)
    if poster_name:
        uploads.write(poster_name, JPEG_POSTER)
    pin_id = f"up-{uuid.uuid4().hex}"
    now = time.time()
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, file, width, height, status, "
            "published_at, created_at) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pin_id,
                user["id"],
                "Видео",
                poster_name or video_name,
                320,
                240,
                status,
                now if status == "published" else None,
                now,
            ),
        )
        conn.execute(
            "insert into pin_slides (id, pin_id, position, kind, file, width, height, "
            "duration_ms, poster) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"sl-{uuid.uuid4().hex}",
                pin_id,
                0,
                "video",
                video_name,
                320,
                240,
                2000,
                poster_name,
            ),
        )
    return pin_id, video_name, poster_name


def test_slide_images_adds_frames_after_poster(user, monkeypatch):
    monkeypatch.setattr(
        video, "extract_frames", lambda name, count=4, max_width=480: [FRAME_1, b"", FRAME_2]
    )
    pin_id, video_name, poster_name = _make_video_pin(user)
    with connection() as conn:
        images = asyncio.run(autoreview.slide_images(conn, pin_id))

    names = [name for name, _mime, _data in images]
    assert names[0] == poster_name
    assert names[1] == f"{video_name}#frame1"
    assert names[2] == f"{video_name}#frame3", "пустые байты пропускаются, нумерация от исходных кадров"
    assert [mime for _name, mime, _data in images] == ["image/jpeg"] * 3
    assert [data for _name, _mime, data in images] == [JPEG_POSTER, FRAME_1, FRAME_2]


def test_slide_images_video_without_poster_still_gets_frames(user, monkeypatch):
    monkeypatch.setattr(
        video, "extract_frames", lambda name, count=4, max_width=480: [FRAME_1]
    )
    pin_id, video_name, _poster = _make_video_pin(user, poster=False)
    with connection() as conn:
        images = asyncio.run(autoreview.slide_images(conn, pin_id))
    assert [(n, m) for n, m, _d in images] == [(f"{video_name}#frame1", "image/jpeg")]


def test_processing_moderates_poster_and_frames(user, monkeypatch):
    calls = []

    def fake_classify(data):
        if data in (FRAME_1, FRAME_2):
            # кадр из середины ролика — NSFW, постер чистый
            return {"sfw": 0.01, "nsfw": 0.99}
        calls.append(data)
        return {"sfw": 0.99, "nsfw": 0.01}

    monkeypatch.setattr(processing.local_moderation, "enabled", lambda: True)
    monkeypatch.setattr(processing.local_moderation, "classify_image_bytes", fake_classify)
    monkeypatch.setattr(processing.local_text_moderation, "enabled", lambda: False)
    monkeypatch.setattr(processing.pins, "embeddings_enabled", lambda: False)
    monkeypatch.setattr(video, "extract_frames", lambda name, count=4, max_width=480: [FRAME_1, FRAME_2])

    pin_id, video_name, poster_name = _make_video_pin(user, status="processing")
    asyncio.run(processing.run_pin_processing(pin_id))

    with connection() as conn:
        pin = conn.execute(
            "select status, processing_error from pins where id = ?", (pin_id,)
        ).fetchone()
        step = conn.execute(
            "select status, detail from pin_processing_steps "
            "where pin_id = ? and step = 'moderation_local'",
            (pin_id,),
        ).fetchone()

    assert pin["status"] == "rejected", pin["processing_error"]
    detail = __import__("json").loads(step["detail"])
    files = [score["file"] for score in detail["scores"]]
    assert files == [poster_name, f"{video_name}#frame1", f"{video_name}#frame2"]
    assert detail["maxNsfw"] == pytest.approx(0.99)
    # постер классифицирован один раз, кадры — тоже через классификатор
    assert calls == [JPEG_POSTER]


def test_slide_images_external_pin_unchanged(user, monkeypatch):
    """Внешний пин (source_url) не трогаем: кадры видео для него не снимаются."""
    def fail(*_a, **_k):
        raise AssertionError("extract_frames не должен вызываться для внешнего пина")

    monkeypatch.setattr(video, "extract_frames", fail)
    pin_id = f"ov-{uuid.uuid4().hex}"
    now = time.time()
    with connection() as conn:
        conn.execute(
            "insert into pins (id, user_id, title, file, source_url, width, height, "
            "status, published_at, created_at) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pin_id,
                user["id"],
                "Внешний",
                "",
                "https://images.example.test/pic.jpg",
                320,
                240,
                "published",
                now,
                now,
            ),
        )
    async def no_remote(_url):
        return None

    monkeypatch.setattr(autoreview, "_remote_image_bytes", no_remote)
    with connection() as conn:
        assert asyncio.run(autoreview.slide_images(conn, pin_id)) == []
