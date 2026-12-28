"""Quiet background music made here from plain tones, so nobody else holds rights to it, and a
soft pop when something appears."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

RATE = 32000
# chords as semitones from A3; seconds per beat; loudness of the low held note
MOODS = {
    "calm": ([(0, 4, 7), (-3, 0, 4), (5, 9, 12), (7, 11, 14)], 0.52, 0.5), "happy": ([(3, 7, 10), (8, 12, 15), (10, 14, 17), (3, 7, 12)], 0.34, 0.35),
    "sad": ([(0, 3, 7), (-4, 0, 3), (3, 7, 10), (-2, 2, 5)], 0.72, 0.6), "tense": ([(0, 3, 7), (0, 3, 8), (-2, 1, 5), (-1, 3, 6)], 0.29, 0.9),
    "epic": ([(0, 3, 7), (-4, 0, 3), (3, 7, 10), (-2, 2, 5)], 0.36, 0.9), "mystery": ([(0, 3, 6), (1, 4, 8), (0, 3, 7), (-1, 3, 6)], 0.62, 0.7)}
_PATTERN = {"calm": (0, 1, 2, 1), "happy": (0, 2, 1, 2), "sad": (0, 1, 2, 1), "tense": (0, 0, 1, 0), "epic": (0, 1, 2, 2), "mystery": (2, 0, 1, 0)}


def _hz(n: float) -> float:
    return 220.0 * 2 ** (n / 12)


def _pluck(n: float, seconds: float, bright: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    f = _hz(n)
    wave_ = np.sin(2 * np.pi * f * t) + 0.45 * np.sin(4 * np.pi * f * t) * np.exp(-t * 5) + bright * np.sin(6 * np.pi * f * t) * np.exp(-t * 9)
    return (wave_ * np.exp(-t * 3.2) * np.minimum(1, t * 150)).astype(np.float32)


def _pad(chord, seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    out = sum(np.sin(2 * np.pi * _hz(n - 12) * t * (1 + d)) for n in chord for d in (0, 0.0025))
    edge = np.minimum(1, np.minimum(t / 0.5, (seconds - t) / 0.5))
    return (out * edge / 6).astype(np.float32)


def _loop(mood: str) -> np.ndarray:
    chords, beat, low = MOODS[mood]
    bar = beat * 8
    out = np.zeros(int(bar * len(chords) * 2 * RATE) + RATE * 2, np.float32)

    def put(at: float, sound: np.ndarray, gain: float):
        i = int(at * RATE)
        out[i:i + len(sound)] += sound[: len(out) - i] * gain

    for c in range(len(chords) * 2):
        chord, at = chords[c % len(chords)], c * bar
        put(at, _pad(chord, bar), 0.5)
        put(at, _pluck(chord[0] - 24, 2.0, 0.2), low)
        put(at + beat * 4, _pluck(chord[0] - 24, 2.0, 0.2), low * 0.7)
        for k in range(8):
            if c >= len(chords) and k in (3, 7) and mood in ("calm", "sad", "mystery"):
                continue
            put(at + k * beat, _pluck(chord[_PATTERN[mood][k % 4]] + (12 if c >= len(chords) and k % 4 == 2 else 0), 1.6, 0.25), 0.42)
    end = int(bar * len(chords) * 2 * RATE)
    out[: len(out) - end] += out[end:]  # the tail rings into the repeat
    return out[:end] / np.abs(out[:end]).max()


def write(file: Path, shots: list[dict], total: float) -> None:
    n = int(total * RATE)
    track, start = np.zeros(n, np.float32), 0
    while start < len(shots):
        stop = start
        while stop < len(shots) and shots[stop]["mood"] == shots[start]["mood"]:
            stop += 1
        a, b = int(shots[start]["start"] * RATE), int(shots[stop]["start"] * RATE) if stop < len(shots) else n
        loop = _loop(shots[start]["mood"])
        piece = np.tile(loop, (b - a) // len(loop) + 1)[: b - a]
        k = min(len(piece) // 2, int(1.2 * RATE))
        if k:
            piece[:k] *= np.linspace(0, 1, k, dtype=np.float32)
            piece[-k:] *= np.linspace(1, 0, k, dtype=np.float32)
        track[a:b] += piece * 0.55
        start = stop
    t = np.arange(int(0.09 * RATE)) / RATE
    pop = (np.sin(2 * np.pi * (420 + 2600 * t) * t) * np.exp(-t * 42)).astype(np.float32) * 0.8
    for s in shots:
        for q in {i.get("from", 0) for i in s["items"]}:
            i = int((s["start"] + (s["cues"][min(q, len(s["cues"]) - 1)] if q else 0.05)) * RATE)
            if 0 <= i < n:
                m = min(len(pop), n - i)
                track[i:i + m] += pop[:m]
    with wave.open(str(file), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(track, -1, 1) * 32000).astype("<i2").tobytes())
