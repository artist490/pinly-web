#!/usr/bin/env python
# Генерация звуковой дорожки ролика: тёплый эмбиент + мягкие акценты.
# Музыка синтезируется, поэтому лицензионных вопросов не возникает.
#
# Запуск: python docs/promo/ad/make-audio.py

import math
import os
import struct
import sys
import wave

import numpy as np

SR = 44100
DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
# События звука привязаны к сценам мастер-версии и масштабируются под хронометраж.
SCALE = DURATION / 30.0
NAME = "master-mix" if DURATION >= 29 else f"short-mix-{int(DURATION)}s"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "audio", NAME + ".wav")

rng = np.random.default_rng(20240517)
t = np.arange(int(SR * DURATION)) / SR


def env_ad(n, attack, decay, sustain=0.0, release=0.2):
    e = np.ones(n)
    a = max(1, int(attack * SR))
    r = max(1, int(release * SR))
    e[:a] = np.linspace(0, 1, a)
    if decay > 0:
        d = min(n - a, int(decay * SR))
        if d > 0:
            e[a:a + d] = np.linspace(1, sustain, d)
    if r > 0 and n > r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def tone(freq, n, harmonics=(1.0, 0.35, 0.12), detune=0.0):
    out = np.zeros(n)
    for i, amp in enumerate(harmonics, start=1):
        out += amp * np.sin(2 * np.pi * freq * i * (1 + detune) * np.arange(n) / SR)
    return out / max(1, sum(harmonics))


def add(dst, src, at, gain=1.0):
    start = int(at * SR)
    end = min(len(dst), start + len(src))
    if start < len(dst) and end > start:
        dst[start:end] += src[: end - start] * gain
    return dst


def soft_click(dur=0.16, freq=2600):
    n = int(dur * SR)
    noise = rng.normal(0, 1, n)
    # простой однополюсный фильтр — мягкий «пшш»
    filtered = np.zeros(n)
    prev = 0.0
    for i in range(n):
        prev = prev * 0.82 + noise[i] * 0.18
        filtered[i] = prev
    body = tone(freq, n, (1.0, 0.2), detune=0.01)
    return (filtered * env_ad(n, 0.002, 0.0, release=0.12) * 0.5 + body * 0.25) * env_ad(n, 0.002, 0.0, release=0.1)


def chime(dur=1.8, freq=880.0):
    n = int(dur * SR)
    e = env_ad(n, 0.01, 0.0, release=dur * 0.9)
    out = tone(freq, n, (1.0, 0.5, 0.25, 0.12))
    out += 0.6 * tone(freq * 1.5, n, (1.0, 0.3))
    out += 0.35 * tone(freq * 2.0, n, (1.0, 0.2))
    return out * e * 0.35


def whoosh(dur=1.2):
    n = int(dur * SR)
    noise = rng.normal(0, 1, n)
    kernel = np.hanning(n)
    filtered = np.convolve(noise, kernel / kernel.sum(), mode="same")
    return filtered * env_ad(n, 0.25, 0.0, release=0.5) * 1.6


mix = np.zeros(int(SR * DURATION))

# --- Тёплый пад: четыре аккорда по 7.5 с ----------------------------------
CHORDS = [
    (261.63, 329.63, 392.00, 493.88),   # Cmaj7
    (220.00, 261.63, 329.63, 392.00),   # Am7
    (174.61, 220.00, 261.63, 349.23),   # Fmaj7
    (196.00, 246.94, 293.66, 392.00),   # G
]
chord_len = DURATION / len(CHORDS)
for ci, chord in enumerate(CHORDS):
    start = ci * chord_len
    n = int(chord_len * SR)
    e = env_ad(n, 1.6, 0.0, release=2.2)
    pad = np.zeros(n)
    for f in chord:
        pad += tone(f, n, (1.0, 0.28, 0.08), detune=0.002)
        pad += 0.5 * tone(f * 2, n, (1.0, 0.15), detune=0.003)
    pad *= e / (len(chord) * 1.5)
    # лёгкое «дыхание» амплитуды
    lfo = 1 + 0.12 * np.sin(2 * np.pi * 0.11 * np.arange(n) / SR)
    add(mix, pad * lfo, start, 0.5)

# --- Низкая опора -------------------------------------------------------
n = int(DURATION * SR)
drone = tone(65.41, n, (1.0, 0.25)) * env_ad(n, 2.0, 0.0, release=3.0)
add(mix, drone, 0, 0.28)

# --- Щипковые ноты: мягкая мелодия ----------------------------------------
PENTA = [261.63, 293.66, 329.63, 392.00, 440.00, 523.25]
beats = np.arange(0.0, DURATION - 0.4, 0.5)
for i, b in enumerate(beats):
    if rng.random() < 0.42:
        continue
    f = PENTA[int(rng.integers(0, len(PENTA)))]
    n = int(1.1 * SR)
    e = env_ad(n, 0.006, 0.0, release=1.0)
    v = tone(f, n, (1.0, 0.28, 0.1)) * e * 0.16
    add(mix, v, b, 1.0)

# --- Акценты по сценам ----------------------------------------------------
for at in (4.2, 10.0, 16.0, 22.0):
    add(mix, soft_click(), at * SCALE - 0.06 * SCALE, 0.5)
add(mix, whoosh(), 22.4 * SCALE, 0.35)
add(mix, chime(), 26.15 * SCALE, 0.8)
add(mix, chime(1.4 * SCALE, 1174.66), 26.45 * SCALE, 0.45)
add(mix, soft_click(0.22, 1800), 26.0 * SCALE, 0.35)

# --- Финальный аккорд ----------------------------------------------------
tail_start = 26.0 * SCALE
n = int(min(3.4 * SCALE, DURATION - tail_start) * SR)
e = env_ad(n, 0.05, 0.0, release=max(0.4, n / SR * 0.7))
tail = np.zeros(n)
for f in (261.63, 329.63, 392.00, 493.88, 587.33):
    tail += tone(f, n, (1.0, 0.35, 0.12))
tail *= e / 6
add(mix, tail, tail_start, 0.45)

# --- Финальная обработка --------------------------------------------------
mix = np.tanh(mix * 1.15) * 0.82
fade = int(0.8 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)
mix[: int(0.4 * SR)] *= np.linspace(0, 1, int(0.4 * SR))

peak = np.max(np.abs(mix))
if peak > 0.97:
    mix *= 0.97 / peak

stereo = np.stack([mix, mix * 0.995 + 0.002 * np.roll(mix, 180)], axis=1)
data = (stereo * 32767).astype("<i2")

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with wave.open(OUT, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes(data.tobytes())

rms = 20 * math.log10(np.sqrt(np.mean(mix**2)) + 1e-9)
print(f"{OUT}: {DURATION:.0f} с, RMS {rms:.1f} dBFS, пик {20*math.log10(peak):.1f} dBFS")
