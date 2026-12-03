"""Write the three original beds. Run once: python compose.py"""
import math
import struct
import wave
from pathlib import Path

RATE = 22050


def tone(freq: float, seconds: float, volume: float = 0.2, harm: float = 0.25) -> list[float]:
    n = int(RATE * seconds)
    out = []
    for i in range(n):
        t = i / RATE
        env = min(1.0, i / (RATE * 0.04), (n - i) / (RATE * 0.08))
        sample = math.sin(2 * math.pi * freq * t) + harm * math.sin(2 * math.pi * freq * 2 * t)
        out.append(sample * volume * env)
    return out


def bed(notes: list[tuple[float, float]], path: Path) -> None:
    samples: list[float] = []
    for freq, seconds in notes:
        samples.extend(tone(freq, seconds))
    # a quiet drone under the phrase
    for i, sample in enumerate(samples):
        samples[i] = max(-1, min(1, sample + 0.04 * math.sin(2 * math.pi * 196 * i / RATE)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(b"".join(struct.pack("<h", int(s * 32767 * 0.9)) for s in samples))


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    bed([(392, 0.7), (440, 0.7), (494, 0.9), (440, 0.5), (349, 1.1), (330, 0.8), (294, 1.2)], here / "wedding.wav")
    bed([(523, 0.45), (587, 0.45), (659, 0.6), (587, 0.4), (523, 0.8), (494, 0.9)], here / "birthday.wav")
    bed([(330, 0.8), (349, 0.6), (392, 0.8), (349, 0.5), (330, 1.0), (294, 1.1)], here / "family.wav")
