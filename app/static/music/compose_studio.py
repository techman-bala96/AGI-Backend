"""Synthesize warm, multi-layered, royalty-free cinematic studio BGM beds for Album Intelligence."""
from __future__ import annotations

import json
import math
import wave
from pathlib import Path

import numpy as np

RATE = 44100
ROOT = Path(__file__).resolve().parent


def _adsr(n: int, attack_s: float, decay_s: float, sustain: float, release_s: float) -> np.ndarray:
    a = max(1, int(attack_s * RATE))
    d = max(1, int(decay_s * RATE))
    r = max(1, int(release_s * RATE))
    env = np.full(n, sustain, dtype=np.float32)
    a_end = min(a, n)
    env[:a_end] = np.linspace(0.0, 1.0, a_end, dtype=np.float32)
    d_end = min(a_end + d, n)
    if d_end > a_end:
        env[a_end:d_end] = np.linspace(1.0, sustain, d_end - a_end, dtype=np.float32)
    r_start = max(0, n - r)
    env[r_start:] *= np.linspace(1.0, 0.0, n - r_start, dtype=np.float32)
    return env


def _warm_pad_chord(freqs: list[float], duration_s: float, volume: float = 0.22) -> np.ndarray:
    n = int(duration_s * RATE)
    t = np.arange(n, dtype=np.float32) / RATE
    mix = np.zeros(n, dtype=np.float32)
    for idx, f in enumerate(freqs):
        # Gentle stereo-like detuned warmth + soft harmonics
        detune = 1.0 + (0.0018 if idx % 2 == 0 else -0.0015)
        sig = (
            0.62 * np.sin(2 * np.pi * f * t)
            + 0.24 * np.sin(2 * np.pi * f * detune * t + 0.4)
            + 0.10 * np.sin(2 * np.pi * f * 2.0 * t)
            + 0.04 * np.sin(2 * np.pi * f * 3.0 * t)
        )
        mix += sig.astype(np.float32)
    mix /= max(1.0, len(freqs))
    env = _adsr(n, 0.45, 0.5, 0.85, 0.65)
    # Slow breathing LFO
    lfo = 0.92 + 0.08 * np.sin(2 * np.pi * 0.22 * t)
    return (mix * env * lfo * volume).astype(np.float32)


def _piano_pluck(freq: float, duration_s: float, volume: float = 0.20) -> np.ndarray:
    n = int(duration_s * RATE)
    t = np.arange(n, dtype=np.float32) / RATE
    decay = np.exp(-t * 3.2)
    attack = np.minimum(1.0, t / 0.012)
    sig = (
        0.65 * np.sin(2 * np.pi * freq * t)
        + 0.22 * np.sin(2 * np.pi * freq * 2.0 * t) * np.exp(-t * 1.6)
        + 0.09 * np.sin(2 * np.pi * freq * 3.0 * t) * np.exp(-t * 3.5)
        + 0.04 * np.sin(2 * np.pi * freq * 4.0 * t) * np.exp(-t * 5.0)
    )
    return (sig * decay * attack * volume).astype(np.float32)


def _soft_kick(duration_s: float = 0.18, volume: float = 0.22) -> np.ndarray:
    n = int(duration_s * RATE)
    t = np.arange(n, dtype=np.float32) / RATE
    freq = 92.0 * np.exp(-t * 18.0) + 46.0
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    env = np.exp(-t * 16.0) * np.minimum(1.0, t / 0.004)
    return (np.sin(phase) * env * volume).astype(np.float32)


def _write_stereo_wav(path: Path, left: np.ndarray, right: np.ndarray) -> None:
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    scale = 0.88 / peak
    l16 = np.clip(left * scale * 32767.0, -32767, 32767).astype(np.int16)
    r16 = np.clip(right * scale * 32767.0, -32767, 32767).astype(np.int16)
    interleaved = np.empty(l16.size * 2, dtype=np.int16)
    interleaved[0::2] = l16
    interleaved[1::2] = r16
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(interleaved.tobytes())


def _render_track(
    path: Path,
    bpm: int,
    chords: list[list[float]],
    arpeggio_offsets: list[int],
    bars_per_chord: int = 2,
    cycles: int = 2,
    with_pulse: bool = False,
) -> float:
    beat_s = 60.0 / bpm
    bar_s = beat_s * 4
    chord_s = bar_s * bars_per_chord
    total_s = chord_s * len(chords) * cycles
    total_n = int(total_s * RATE) + RATE
    left = np.zeros(total_n, dtype=np.float32)
    right = np.zeros(total_n, dtype=np.float32)

    cursor_s = 0.0
    for _cycle in range(cycles):
        for chord in chords:
            start = int(cursor_s * RATE)
            pad = _warm_pad_chord(chord, chord_s + 0.35, volume=0.26)
            end = min(total_n, start + pad.size)
            left[start:end] += pad[: end - start]
            right[start:end] += pad[: end - start] * 0.96

            # Warm sub-bass root note
            root = chord[0] / 2.0
            bass = _warm_pad_chord([root], chord_s + 0.2, volume=0.14)
            b_end = min(total_n, start + bass.size)
            left[start:b_end] += bass[: b_end - start]
            right[start:b_end] += bass[: b_end - start]

            # Gentle piano/harp arpeggio locked to eighth/quarter beats
            steps = bars_per_chord * 4
            for step in range(steps):
                note_idx = arpeggio_offsets[step % len(arpeggio_offsets)] % len(chord)
                note_freq = chord[note_idx] * (2.0 if step % 4 == 3 else 1.0)
                pluck = _piano_pluck(note_freq, min(1.6, beat_s * 2.2), volume=0.22)
                p_start = int((cursor_s + step * beat_s) * RATE)
                p_end = min(total_n, p_start + pluck.size)
                pan = 0.35 if step % 2 == 0 else 0.65
                left[p_start:p_end] += pluck[: p_end - p_start] * (1.0 - pan * 0.4)
                right[p_start:p_end] += pluck[: p_end - p_start] * (0.6 + pan * 0.4)

                if with_pulse and step % 2 == 0:
                    kick = _soft_kick(volume=0.20 if step % 4 == 0 else 0.11)
                    k_end = min(total_n, p_start + kick.size)
                    left[p_start:k_end] += kick[: k_end - p_start]
                    right[p_start:k_end] += kick[: k_end - p_start]

            cursor_s += chord_s

    # Simple warm reverb tail via delayed attenuated feedback
    delay_n = int(0.11 * RATE)
    left[delay_n:] += left[:-delay_n] * 0.22
    right[delay_n:] += right[:-delay_n] * 0.22

    # Trim to exact seamless loop length with subtle crossfade edges
    exact_n = int(total_s * RATE)
    left = left[:exact_n]
    right = right[:exact_n]
    fade_n = int(0.08 * RATE)
    left[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    right[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    left[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
    right[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)

    _write_stereo_wav(path, left, right)
    return round(total_s, 2)


def build_all() -> None:
    specs = [
        {
            "id": "royal-strings",
            "title": "Royal Strings & Piano",
            "mood": "Romantic · Ceremonial",
            "bpm": 84,
            "events": ["wedding", "reception", "engagement"],
            "file": "royal_strings.wav",
            "chords": [
                [261.63, 329.63, 392.00, 493.88],  # Cmaj7
                [220.00, 261.63, 329.63, 392.00],  # Am7
                [174.61, 220.00, 261.63, 329.63],  # Fmaj7
                [196.00, 246.94, 293.66, 392.00],  # G
            ],
            "arp": [0, 1, 2, 3, 2, 1, 3, 2],
            "pulse": False,
        },
        {
            "id": "warm-cinema",
            "title": "Golden Hour Cinema",
            "mood": "Warm · Emotional",
            "bpm": 90,
            "events": ["wedding", "family", "baby-shower", "custom"],
            "file": "warm_cinema.wav",
            "chords": [
                [293.66, 369.99, 440.00, 554.37],  # Dmaj7
                [246.94, 293.66, 369.99, 440.00],  # Bm7
                [196.00, 246.94, 293.66, 369.99],  # Gmaj7
                [220.00, 277.18, 329.63, 440.00],  # A
            ],
            "arp": [0, 2, 1, 3, 0, 2, 3, 1],
            "pulse": True,
        },
        {
            "id": "celebration-groove",
            "title": "Joyful Celebration",
            "mood": "Upbeat · Festive",
            "bpm": 108,
            "events": ["birthday", "reception", "wedding", "family"],
            "file": "celebration_groove.wav",
            "chords": [
                [329.63, 415.30, 493.88, 622.25],  # Emaj7
                [277.18, 329.63, 415.30, 493.88],  # C#m7
                [220.00, 277.18, 329.63, 415.30],  # Amaj7
                [246.94, 311.13, 369.99, 493.88],  # B
            ],
            "arp": [0, 1, 2, 1, 3, 2, 1, 3],
            "pulse": True,
        },
        {
            "id": "editorial-minimal",
            "title": "Modern Editorial Pulse",
            "mood": "Crisp · Contemporary",
            "bpm": 96,
            "events": ["corporate", "engagement", "custom", "reception"],
            "file": "editorial_minimal.wav",
            "chords": [
                [233.08, 293.66, 349.23, 440.00],  # Bbmaj7
                [196.00, 233.08, 293.66, 349.23],  # Gm7
                [261.63, 311.13, 392.00, 466.16],  # Cm7
                [174.61, 220.00, 261.63, 349.23],  # F
            ],
            "arp": [0, 2, 3, 2, 1, 3, 2, 0],
            "pulse": True,
        },
    ]

    studio_meta = []
    for spec in specs:
        dur = _render_track(
            ROOT / spec["file"],
            bpm=spec["bpm"],
            chords=spec["chords"],
            arpeggio_offsets=spec["arp"],
            bars_per_chord=1,
            cycles=2,
            with_pulse=spec["pulse"],
        )
        studio_meta.append(
            {
                "id": spec["id"],
                "title": spec["title"],
                "mood": spec["mood"],
                "bpm": spec["bpm"],
                "duration_s": dur,
                "events": spec["events"],
                "file": spec["file"],
                "studio": True,
                "license": "Original composition. Royalty-free. Written for Album Intelligence.",
            }
        )

    lib_path = ROOT / "library.json"
    existing = json.loads(lib_path.read_text(encoding="utf-8")) if lib_path.exists() else []
    legacy = [row for row in existing if not row.get("studio")]
    merged = studio_meta + legacy
    lib_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(studio_meta)} studio tracks in {ROOT}")


if __name__ == "__main__":
    build_all()
