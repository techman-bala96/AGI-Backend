"""A royalty-free music bed made here, note by note, so every film ships with licensed music.

Warm pad, plucked arpeggio, soft bass, kick and shaker at a fixed tempo. The tempo
is shared with the cutter so cuts land on beats.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

BPM = 96.0
BEAT = 60.0 / BPM  # 0.625 s
RATE = 48000

# D major: D  A  Bm  G  (one chord per bar of four beats)
_PROGRESSION = [
    (62, [50, 57, 62, 66, 69]),
    (57, [45, 57, 61, 64, 69]),
    (59, [47, 59, 62, 66, 71]),
    (55, [43, 55, 59, 62, 67]),
]


def _hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def _pluck(freq: float, seconds: float, rng: np.random.Generator) -> np.ndarray:
    """Karplus-Strong plucked string."""
    count = int(seconds * RATE)
    period = max(2, int(RATE / freq))
    buffer = rng.uniform(-1, 1, period)
    out = np.empty(count)
    for index in range(count):
        out[index] = buffer[index % period]
        buffer[index % period] = 0.497 * (buffer[index % period] + buffer[(index + 1) % period])
    return out


def _lowpass(signal: np.ndarray, alpha: float) -> np.ndarray:
    spectrum = np.fft.rfft(signal)
    freqs = np.fft.rfftfreq(len(signal), 1 / RATE)
    spectrum *= 1 / (1 + (freqs / alpha) ** 4)
    return np.fft.irfft(spectrum, len(signal))


def _reverb(signal: np.ndarray, seconds: float = 1.8, mix: float = 0.22, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    length = int(seconds * RATE)
    impulse = rng.standard_normal(length) * np.exp(-np.arange(length) / (0.35 * RATE))
    impulse /= np.sqrt(np.sum(impulse**2))
    size = 1 << int(np.ceil(np.log2(len(signal) + length)))
    wet = np.fft.irfft(np.fft.rfft(signal, size) * np.fft.rfft(impulse, size), size)[: len(signal)]
    return (1 - mix) * signal + mix * wet


def synthesize_bed(seconds: float, *, intro_beats: int = 6, seed: int = 11) -> np.ndarray:
    """Return a stereo float array (n, 2) in -1..1. The first intro_beats are pad only."""
    rng = np.random.default_rng(seed)
    total = int((seconds + 3.0) * RATE)
    time = np.arange(total) / RATE
    pad = np.zeros(total)
    bass = np.zeros(total)
    keys = np.zeros(total)
    drums = np.zeros(total)
    bar = 4 * BEAT
    bars = int(np.ceil(total / RATE / bar))
    eighth = BEAT / 2
    pluck_cache: dict[int, np.ndarray] = {}
    for number in range(bars):
        root, chord = _PROGRESSION[number % len(_PROGRESSION)]
        start = int(number * bar * RATE)
        end = min(total, int((number + 1) * bar * RATE) + int(0.4 * RATE))
        span = np.arange(end - start) / RATE
        envelope = np.minimum(1, span / 0.6) * np.exp(-np.maximum(0, span - bar) / 0.25)
        for note in chord[1:]:
            for detune in (-0.06, 0.06):
                freq = _hz(note + detune)
                pad[start:end] += envelope * (np.sin(2 * np.pi * freq * span) + 0.3 * np.sin(4 * np.pi * freq * span)) / 6
        bass_env = np.exp(-span / 1.4) * np.minimum(1, span / 0.02)
        bass[start:end] += 0.55 * bass_env * np.sin(2 * np.pi * _hz(chord[0]) * span)
        pattern = [chord[1], chord[2] + 12, chord[3] + 12, chord[4] + 12, chord[3] + 12, chord[2] + 12, chord[4], chord[3] + 12]
        for step, note in enumerate(pattern):
            at = int((number * bar + step * eighth) * RATE)
            if at >= total:
                break
            if note not in pluck_cache:
                pluck_cache[note] = _pluck(_hz(note), 1.2, rng) * np.exp(-np.arange(int(1.2 * RATE)) / (0.45 * RATE))
            piece = pluck_cache[note][: total - at]
            keys[at : at + len(piece)] += (0.32 if step % 2 == 0 else 0.22) * piece
    kick_n = int(0.25 * RATE)
    kick_t = np.arange(kick_n) / RATE
    kick = np.sin(2 * np.pi * (48 + 70 * np.exp(-kick_t * 30)) * kick_t) * np.exp(-kick_t * 14)
    shaker_n = int(0.06 * RATE)
    shaker = np.diff(rng.standard_normal(shaker_n + 1)) * np.exp(-np.arange(shaker_n) / (0.012 * RATE))
    beats = int(total / RATE / BEAT)
    for beat in range(beats):
        at = int(beat * BEAT * RATE)
        if beat < intro_beats:
            continue
        if beat % 2 == 0:
            piece = kick[: total - at]
            drums[at : at + len(piece)] += 0.5 * piece
        off = at + int(eighth * RATE)
        piece = shaker[: max(0, total - off)]
        drums[off : off + len(piece)] += 0.07 * piece
    groove = np.clip((time - intro_beats * BEAT) / (2 * BEAT), 0, 1)
    pad = _lowpass(pad, 2400)
    keys = _lowpass(keys, 5200)
    left = 0.55 * pad + 0.6 * bass * groove + 0.5 * keys * (0.35 + 0.65 * groove) + drums
    right = 0.55 * pad + 0.6 * bass * groove + 0.45 * np.roll(keys, int(0.011 * RATE)) * (0.35 + 0.65 * groove) + drums
    stereo = np.stack([_reverb(left, seed=3), _reverb(right, seed=5)], axis=1)[: int(seconds * RATE)]
    fade = int(min(2.5, seconds / 4) * RATE)
    stereo[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 1.5
    stereo[: int(0.05 * RATE)] *= np.linspace(0, 1, int(0.05 * RATE))[:, None]
    peak = np.max(np.abs(stereo)) or 1.0
    return stereo / peak * 0.8


def write_bed(path: Path, seconds: float, *, intro_beats: int = 6) -> Path:
    audio = synthesize_bed(seconds, intro_beats=intro_beats)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes((audio * 32767).astype("<i2").tobytes())
    return path
