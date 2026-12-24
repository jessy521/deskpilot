"""Writes music.wav: a quiet bed for the demo video, made from plain tones here, so nobody else has rights to it.

    python3 design/video/music.py

Twelve bars over 35 seconds: a soft pad, a low note and a plucked figure. The last chord lands with the end card.
"""
import pathlib
import wave

import numpy as np

RATE, LENGTH, BARS = 48000, 35.0, 12
BAR = LENGTH / BARS
rng = np.random.default_rng(7)
out = np.zeros((int(RATE * LENGTH), 2))


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def add(sound, start, pan=0.0):
    i = int(start * RATE)
    sound = sound[: max(0, len(out) - i)]
    out[i:i + len(sound), 0] += sound * np.sqrt((1 - pan) / 2)
    out[i:i + len(sound), 1] += sound * np.sqrt((1 + pan) / 2)


def pad(note, start, length, level):
    t = np.arange(int((length + 1.2) * RATE)) / RATE
    shape = np.minimum(1, t / 0.9) * np.clip((length + 1.2 - t) / 1.4, 0, 1)
    for cents, pan in ((-4, -0.6), (4, 0.6)):
        f = hz(note + cents / 100)
        add(level * shape * (np.sin(2 * np.pi * f * t) + 0.22 * np.sin(4 * np.pi * f * t) + 0.06 * np.sin(6 * np.pi * f * t)), start, pan)


def pluck(note, start, level, pan):
    t = np.arange(int(1.8 * RATE)) / RATE
    f = hz(note)
    tone = np.sin(2 * np.pi * f * t) * np.exp(-3.2 * t) + 0.25 * np.sin(2 * np.pi * 3.0 * f * t) * np.exp(-9 * t)
    add(level * np.minimum(1, t / 0.004) * tone, start, pan)


C, AM, F, G = (48, 55, 60, 64, 71), (45, 55, 60, 64, 67), (41, 57, 60, 64, 69), (43, 55, 59, 62, 69)
SONG = [C, AM, F, G, C, AM, F, G, AM, F, C, C]
FIGURE = (1, 3, 2, 4, 3, 2)
for bar, chord in enumerate(SONG):
    start = bar * BAR
    for note in chord[1:]:
        pad(note, start, BAR, 0.035)
    pad(chord[0], start, BAR, 0.07)
    if bar == BARS - 1:  # the last bar only rings out
        continue
    for step, which in enumerate(FIGURE):
        if bar == 0 and step < 2:
            continue
        soft = 0.7 + 0.3 * rng.random()
        pluck(chord[which] + 12, start + step * BAR / 6 + rng.normal(0, 0.006), 0.085 * soft, 0.35 * (-1) ** step)

# a small room: a few quiet echoes, crossed left to right
for delay, level in ((0.243, 0.28), (0.391, 0.2), (0.617, 0.13)):
    n = int(delay * RATE)
    out[n:] += level * out[:-n, ::-1].copy()

t = np.arange(len(out)) / RATE
out *= (np.minimum(1, t / 0.8) * np.clip((LENGTH - 0.1 - t) / 2.5, 0, 1))[:, None]
out *= 0.7 / np.abs(out).max()
with wave.open(str(pathlib.Path(__file__).resolve().parent / "music.wav"), "wb") as f:
    f.setnchannels(2), f.setsampwidth(2), f.setframerate(RATE)
    f.writeframes((out * 32767).astype("<i2").tobytes())
