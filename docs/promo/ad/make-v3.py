"""Сборка ролика v3: монтаж, музыка пользователя и звуковые эффекты.

Монтаж: из анимационного ролика и сцены с телефоном собирается один ряд,
в котором анимация подвинута внутрь (медленный наезд с дрейфом камеры),
а сцена с телефоном идёт в середине.

Звук: музыка пользователя режется по сильной доле, поверх неё кладутся
звуковые эффекты CC0 из assets/sfx.

Запуск:
    PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v3.py --format=master
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, '..', 'out')
MUSIC = os.path.join(ROOT, 'assets', 'music', 'user-track.mp3')
SFX = os.path.join(ROOT, 'assets', 'sfx')
PHONE = os.path.join(ROOT, 'assets', 'phone')

# Смычка: анимация → телефон → анимация.
# (начало, конец) в секундах исходников.
PLANS = {
    'master': {
        'size': (1920, 1080),
        'a': (0.0, 7.6),
        'b': (0.0, 9.6),
        'c': (16.0, 29.6),
        'music_start': 30.22,
        'sfx': [
            ('sfx-whoosh.mp3', 0.05, 0.55),
            ('sfx-whoosh-deep.mp3', 7.30, 0.75),
            ('sfx-click.mp3', 9.75, 0.90),
            ('sfx-pop.mp3', 12.65, 0.70),
            ('sfx-whoosh.mp3', 16.55, 0.50),
            ('sfx-pop.mp3', 17.20, 0.55),
            ('sfx-sparkle.mp3', 26.60, 0.80),
        ],
    },
    'vertical': {
        'size': (1080, 1920),
        'a': (0.0, 3.8),
        'b': (0.0, 6.0),
        'c': (8.0, 14.8),
        'music_start': 30.22,
        'sfx': [
            ('sfx-whoosh.mp3', 0.05, 0.55),
            ('sfx-whoosh-deep.mp3', 3.50, 0.70),
            ('sfx-click.mp3', 5.95, 0.90),
            ('sfx-pop.mp3', 8.85, 0.70),
            ('sfx-whoosh.mp3', 9.15, 0.50),
            ('sfx-sparkle.mp3', 13.20, 0.80),
        ],
    },
}
PLANS['square'] = dict(PLANS['vertical'], size=(1080, 1080))


def run(cmd):
    sys.stderr.write('  ' + ' '.join(cmd[:5]) + ' …\n')
    subprocess.run(cmd, check=True)


def drift_filter(w, h):
    """Медленный наезд с дрейфом камеры — статичная сцена оживает."""
    sw, sh = int(w * 1.08) // 2 * 2, int(h * 1.08) // 2 * 2
    return (f'scale={sw}:{sh},crop={w}:{h}:'
            f"x='(in_w-out_w)/2+40*sin(t*0.45)':y='(in_h-out_h)/2+18*cos(t*0.33)'")


def build_video(plan, animated, phone, work):
    w, h = plan['size']
    (a0, a1), (b0, b1), (c0, c1) = plan['a'], plan['b'], plan['c']
    x1_dur, x2_dur = 0.35, 0.30
    drift = drift_filter(w, h)

    fc = ';'.join([
        f'[0:v]trim={a0}:{a1},setpts=PTS-STARTPTS,fps=30,{drift},setsar=1[a]',
        f'[1:v]trim={b0}:{b1},setpts=PTS-STARTPTS,fps=30,setsar=1[b]',
        f'[0:v]trim={c0}:{c1},setpts=PTS-STARTPTS,fps=30,{drift},setsar=1[c]',
    ])

    len_a, len_b, len_c = a1 - a0, b1 - b0, c1 - c0
    off1 = len_a - x1_dur
    total_ab = len_a + len_b - x1_dur
    off2 = total_ab - x2_dur
    total = total_ab + len_c - x2_dur

    fc += ';' + ';'.join([
        f'[a][b]xfade=transition=fadewhite:duration={x1_dur}:offset={off1:.3f}[x1]',
        f'[x1][c]xfade=transition=fadeblack:duration={x2_dur}:offset={off2:.3f}[v]',
    ])

    out = os.path.join(work, 'video.mp4')
    run([
        'ffmpeg', '-y', '-v', 'error',
        '-i', animated, '-i', phone,
        '-filter_complex', fc, '-map', '[v]',
        '-c:v', 'libx264', '-preset', 'medium', '-crf', '19',
        '-pix_fmt', 'yuv420p', '-r', '30', out,
    ])
    return out, total


def build_audio(plan, duration, work):
    music = os.path.join(work, 'music.wav')
    run([
        'ffmpeg', '-y', '-v', 'error',
        '-ss', f"{plan['music_start']}", '-t', f"{duration + 0.6}", '-i', MUSIC,
        '-af', 'afade=t=in:st=0:d=0.5,'
               f'afade=t=out:st={max(0.1, duration - 1.4):.2f}:d=1.4,'
               'loudnorm=I=-15:TP=-2.0:LRA=11',
        '-ar', '48000', '-ac', '2', music,
    ])

    sfx = plan['sfx']
    names = []
    for name, _, _ in sfx:
        if name not in names:
            names.append(name)

    inputs = ['-i', music]
    for name in names:
        inputs += ['-i', os.path.join(SFX, name)]

    parts = []
    counts = {}
    for idx, name in enumerate(names, start=1):
        n = sum(1 for x in sfx if x[0] == name)
        counts[name] = n
        if n > 1:
            parts.append(f'[{idx}:a]asplit={n}' + ''.join(f'[s{idx}_{k}]' for k in range(1, n + 1)))

    seen = {}
    mix_in = ['[0:a]anull[m]']
    for i, (name, at, vol) in enumerate(sfx):
        idx = names.index(name) + 1
        occ = seen.get(name, 0)
        seen[name] = occ + 1
        src = f'[s{idx}_{occ + 1}]' if counts[name] > 1 else f'[{idx}:a]'
        delay = int(round(at * 1000))
        # all=1 — задержка на все каналы (часть эффектов моно).
        parts.append(f'{src}adelay={delay}:all=1,volume={vol:.2f}[a{i}]')
        mix_in.append(f'[a{i}]')

    fc = ';'.join(parts + [
        '[0:a]anull[m];[m]' + ''.join(mix_in[1:]) + f'amix=inputs={len(mix_in)}:normalize=0,'
        'alimiter=limit=0.95:attack=5:release=50,'
        'loudnorm=I=-14:TP=-1.5:LRA=11[a]',
    ])
    out = os.path.join(work, 'audio.wav')
    run([
        'ffmpeg', '-y', '-v', 'error'] + inputs + [
        '-filter_complex', fc, '-map', '[a]',
        '-ar', '48000', '-ac', '2', '-t', f'{duration}', out,
    ])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--format', default='master')
    ap.add_argument('--keep', action='store_true', help='не удалять временные файлы')
    args = ap.parse_args()

    plan = PLANS[args.format]
    animated = os.path.join(OUT, 'pinly-ad-master-30s.mp4' if args.format == 'master'
                            else f'pinly-ad-{args.format}-15s.mp4')
    phone = os.path.join(PHONE, f'scene-{args.format}.mp4')
    if not os.path.exists(animated):
        sys.exit(f'нет исходника: {animated}')
    if not os.path.exists(phone):
        sys.exit(f'нет сцены с телефоном: {phone}')
    if not os.path.exists(MUSIC):
        sys.exit(f'нет музыки: {MUSIC}')

    work = tempfile.mkdtemp(prefix='pinly-v3-')
    try:
        video, duration = build_video(plan, animated, phone, work)
        audio = build_audio(plan, duration, work)
        out = os.path.join(OUT, f'pinly-ad-{args.format}-v3.mp4')
        run([
            'ffmpeg', '-y', '-v', 'error', '-i', video, '-i', audio,
            '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest',
            '-movflags', '+faststart', out,
        ])
        print(f'готово: {out} ({duration:.2f} с)')
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
