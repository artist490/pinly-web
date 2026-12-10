"""Сборка премиального ролика v4.

Сцена: docs/promo/ad/premium-scene.html (живой интерфейс в макете телефона).
Видео: запись сцены Playwright → webm → обрезка, мягкий наезд, mp4 (H.264).
Звук: музыка пользователя + CC0-эффекты по измеренным моментам интерфейса.

Запуск:
    PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v4.py --format=master
"""
import argparse
import json
import math
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")
OUT = os.path.abspath(os.path.join(ROOT, "..", "out"))
TEMP = os.environ.get("TEMP", "C:/Users/Artem/AppData/Local/Temp")

# геометрия готовых сцен; region — где искать мятный знак финальной карточки
PLANS = {
    "master": {"size": (1920, 1080), "temp": "pinly-premium-master", "dur": 31.0,
               "region": (700, 1160, 250, 620), "offset": 1.45},
    "vertical": {"size": (1080, 1920), "temp": "pinly-premium-vertical", "dur": 31.0,
                 "region": (340, 740, 700, 1200), "offset": 1.15},
    "square": {"size": (1080, 1080), "temp": "pinly-premium-square", "dur": 31.0,
               "region": (340, 740, 250, 830), "offset": 0.95},
}

SCENE_END = 27.0    # момент появления финальной карточки в тайминге клипа
TRIM_START = 0.40   # отрезаем первые доли секунды появления телефона
# события интерфейса в тайминге клипа
CLIP_EVENTS = {
    "save": 11.4,     # нажатие мятной кнопки «Сохранить»
    "menu": 13.6,     # раскрытие меню досок
    "boards": 16.2,   # переход в «Ваши доски»
    "board": 18.4,    # открытие доски
    "share": 24.2,    # нажатие «Поделиться»
    "end": 27.0,      # финальная карточка
}


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"ffmpeg вернул {proc.returncode}")
    return proc.stdout


def ad_time(clip_t, offset):
    """Момент события в тайминге финального ролика."""
    return clip_t + offset - TRIM_START


def measure_offset(fmt):
    """Сдвиг записи относительно клипа интерфейса.

    Страница сцены грузится разное время, поэтому момент появления клипа
    в записи плавает. Ориентир — финальная карточка: её знак появляется в
    записи на SCENE_END + сдвиг.
    """
    import numpy as np
    from PIL import Image

    plan = PLANS[fmt]
    src = os.path.join(TEMP, plan["temp"], f"pinly-premium-{fmt}.webm")
    tmp = os.path.join(TEMP, f"pinly-v4-offset-{fmt}.png")
    x0, x1, y0, y1 = plan["region"]
    for i in range(240, 320):
        t = i * 0.1
        run(["ffmpeg", "-v", "error", "-ss", f"{t:.1f}", "-i", src,
             "-frames:v", "1", "-y", tmp])
        im = np.asarray(Image.open(tmp).convert("RGB")).astype(int)
        reg = im[y0:y1, x0:x1]
        d = np.abs(reg - np.array([47, 191, 155])).sum(axis=2)
        if int((d < 90).sum()) > 1200:
            return max(0.0, round(t - SCENE_END - 0.05, 2))
    return plan["offset"]


def build_video(fmt):
    plan = PLANS[fmt]
    src = os.path.join(TEMP, plan["temp"], f"pinly-premium-{fmt}.webm")
    if not os.path.exists(src):
        raise SystemExit(f"нет записи сцены: {src}")
    w, h = plan["size"]
    dur = plan["dur"]
    out = os.path.join(TEMP, f"pinly-v4-{fmt}-video.mp4")
    # Кадр не масштабируем: сцена уже скомпонована точно под размер,
    # любой зум срезал бы края макета телефона. Движение живёт в самой сцене.
    vf = "format=yuv420p"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-ss", str(TRIM_START), "-i", src,
        "-t", str(dur),
        "-vf", vf,
        "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "19",
        "-profile:v", "high", "-level", "4.1", "-movflags", "+faststart",
        out,
    ])
    return out


def build_audio(fmt, dur, offset):
    plan = PLANS[fmt]
    music = os.path.join(ASSETS, "music", "user-track.mp3")
    sfx_dir = os.path.join(ASSETS, "sfx")
    sfx = {
        "whoosh": os.path.join(sfx_dir, "sfx-whoosh.mp3"),
        "deep": os.path.join(sfx_dir, "sfx-whoosh-deep.mp3"),
        "click": os.path.join(sfx_dir, "sfx-click.mp3"),
        "pop": os.path.join(sfx_dir, "sfx-pop.mp3"),
        "sparkle": os.path.join(sfx_dir, "sfx-sparkle.mp3"),
    }
    for path in list(sfx.values()) + [music]:
        if not os.path.exists(path):
            raise SystemExit(f"нет звука: {path}")

    # точки эффектов в тайминге ролика.
    # gain = выравнивание громкости исходника (приведение пика к -6 dBFS) + уровень в миксе.
    NORM = {"click": 18.7, "pop": 15.7, "sparkle": -5.7, "whoosh": 1.3, "deep": -4.1}
    events = [
        ("deep", ad_time(0.0, offset), -8.0),        # мягкий вход
        ("click", ad_time(CLIP_EVENTS["save"], offset), -4.0),
        ("pop", ad_time(CLIP_EVENTS["menu"], offset), -6.0),
        ("whoosh", ad_time(CLIP_EVENTS["boards"], offset), -8.0),
        ("click", ad_time(CLIP_EVENTS["board"], offset), -7.0),
        ("pop", ad_time(CLIP_EVENTS["share"], offset), -5.0),
        ("sparkle", ad_time(CLIP_EVENTS["end"], offset), -7.0),
    ]

    inputs = ["-i", music]
    for name, _, _ in events:
        inputs += ["-i", sfx[name]]

    filters = []
    # музыка: с 30.5 c трека, лёгкий вход
    filters.append(
        f"[0:a]atrim=start=30.5,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=1.2,"
        f"afade=t=out:st={dur - 2.2:.2f}:d=2.2,volume=0.63[m]"
    )
    for i, (name, at, gain) in enumerate(events, start=1):
        total = NORM[name] + gain
        filters.append(
            f"[{i}:a]adelay={int(round(at * 1000))}:all=1,volume={total:.1f}dB[s{i}]"
        )
    labels = "".join(f"[s{i}]" for i in range(1, len(events) + 1))
    filters.append(f"{labels}[m]amix=inputs={len(events) + 1}:normalize=0[mix]")
    filters.append(
        "[mix]loudnorm=I=-14:TP=-1.5:LRA=11,aformat=sample_fmts=fltp:sample_rates=48000,"
        f"atrim=0:{dur},afade=t=out:st={dur - 0.8:.2f}:d=0.8[a]"
    )
    out = os.path.join(TEMP, f"pinly-v4-{fmt}-audio.m4a")
    run([
        "ffmpeg", "-y", "-v", "error", *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[a]", "-c:a", "aac", "-b:a", "192k",
        out,
    ])
    return out, events


def mux(fmt, video, audio):
    plan = PLANS[fmt]
    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, f"pinly-ad-premium-{fmt}-v4.mp4")
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", video, "-i", audio,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "copy", "-movflags", "+faststart",
        out,
    ])
    probe = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_name,width,height",
        "-of", "json", out,
    ])
    info = json.loads(probe)
    return out, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=list(PLANS), default="master")
    args = ap.parse_args()
    fmt = args.format
    dur = PLANS[fmt]["dur"]
    offset = measure_offset(fmt)
    print(f"сдвиг сцены относительно клипа: {offset:.2f} c")
    video = build_video(fmt)
    audio, events = build_audio(fmt, dur, offset)
    out, info = mux(fmt, video, audio)
    print(f"готово: {out}")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    print("эффекты:", [(n, round(t, 2)) for n, t, _ in events])


if __name__ == "__main__":
    main()
