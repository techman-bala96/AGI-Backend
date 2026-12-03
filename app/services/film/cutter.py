"""Read camera footage and choose the moments worth keeping.

Every source clip is sampled at ANALYSIS_FPS. For each sample we measure
brightness, sharpness (Laplacian variance), motion, camera shake (frame-to-frame
translation from phase correlation, minus its smooth path), faces and smiles
(offline YuNet), and the loudness of the clip's own sound. Samples that are
dark, blurry, shaky, or idle are dropped. What is left is split at shot
changes, scored, and the best windows are kept in the order they were filmed.
"""
from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from app.services.ai.yunet_faces import detect_faces
from app.services.film.music import BEAT

ANALYSIS_FPS = 8.0
ANALYSIS_WIDTH = 640
FACE_EVERY = 2  # faces on every 2nd sample (4 per second)

DARK_LUMA = 40.0
BLUR_FLOOR = 22.0
BLUR_RELATIVE = 0.30
SHAKE_JITTER = 0.018  # fraction of the frame width, frame to frame
IDLE_MOTION = 0.9
IDLE_SECONDS = 2.0
SHOT_CHANGE = 0.45
MIN_REPRESENTATIVE = 0.33  # a clip is guaranteed a place only if its best moment is at least this good
_FACE_LOCK = threading.Lock()  # the YuNet detector is shared and not thread-safe


@dataclass
class Source:
    path: Path
    width: int
    height: int
    duration: float
    has_audio: bool
    order: int
    chapter: str = ""
    created: str = ""


@dataclass
class Sample:
    time: float
    luma: float
    sharp: float
    motion: float
    jitter: float
    faces: list[dict]
    face_area: float
    smile: float
    audio: float = 0.0
    shot: int = 0
    bad: list[str] = field(default_factory=list)
    score: float = 0.0


def probe(path: Path, order: int = 0, chapter: str = "") -> Source:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )
    payload = json.loads(result.stdout)
    video = next((s for s in payload["streams"] if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError(f"{path.name} has no video stream.")
    width, height = int(video["width"]), int(video["height"])
    rotation = 0
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            rotation = int(side["rotation"])
    rotation = rotation or int((video.get("tags") or {}).get("rotate", 0) or 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    duration = float(payload["format"].get("duration") or video.get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in payload["streams"])
    created = (payload["format"].get("tags") or {}).get("creation_time", "")
    return Source(path, width, height, duration, has_audio, order, chapter, created)


def _frames(source: Source):
    height = int(round(source.height * ANALYSIS_WIDTH / source.width / 2) * 2)
    command = [
        "ffmpeg", "-v", "error", "-i", str(source.path),
        "-vf", f"fps={ANALYSIS_FPS},scale={ANALYSIS_WIDTH}:{height}",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE)
    size = ANALYSIS_WIDTH * height * 3
    index = 0
    try:
        while True:
            chunk = process.stdout.read(size)
            if len(chunk) < size:
                break
            yield index / ANALYSIS_FPS, np.frombuffer(chunk, np.uint8).reshape(height, ANALYSIS_WIDTH, 3)
            index += 1
    finally:
        process.stdout.close()
        process.wait()


def _audio_levels(source: Source, count: int) -> np.ndarray:
    if not source.has_audio or count == 0:
        return np.zeros(count)
    rate = 16000
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(source.path), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
        capture_output=True,
    )
    pcm = np.frombuffer(result.stdout, "<i2").astype(np.float32) / 32768
    hop = int(rate / ANALYSIS_FPS)
    levels = np.zeros(count)
    for index in range(count):
        piece = pcm[index * hop : (index + 1) * hop]
        if len(piece):
            levels[index] = float(np.sqrt(np.mean(piece**2)))
    return levels


def analyse(source: Source) -> list[Sample]:
    samples: list[Sample] = []
    previous = None
    previous_hist = None
    window = None
    last_faces: list[dict] = []
    shot = 0
    for index, (time, image) in enumerate(_frames(source)):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, max(2, int(160 * gray.shape[0] / gray.shape[1])))).astype(np.float32)
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        motion = 0.0
        shift = (0.0, 0.0)
        if previous is not None:
            motion = float(cv2.absdiff(gray, previous[0]).mean())
            if window is None:
                window = cv2.createHanningWindow(small.shape[::-1], cv2.CV_32F)
            (dx, dy), _response = cv2.phaseCorrelate(previous[1], small, window)
            shift = (dx * gray.shape[1] / 160, dy * gray.shape[1] / 160)
            distance = cv2.compareHist(previous_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
            if distance > SHOT_CHANGE:
                shot += 1
        if index % FACE_EVERY == 0:
            with _FACE_LOCK:
                last_faces = [face for face in detect_faces(image) if face.get("score", 1) >= 0.7]
        faces = last_faces
        area = sum(face["bbox"][2] * face["bbox"][3] for face in faces) / float(gray.size)
        smile = float(np.mean([face["smile"] for face in faces])) if faces else 0.0
        samples.append(
            Sample(
                time=time,
                luma=float(gray.mean()),
                sharp=float(cv2.Laplacian(gray, cv2.CV_64F).var()),
                motion=motion,
                jitter=0.0,
                faces=faces,
                face_area=area,
                smile=smile,
                shot=shot,
            )
        )
        samples[-1].shift = shift  # type: ignore[attr-defined]
        previous = (gray, small)
        previous_hist = hist
    _jitter(samples)
    levels = _audio_levels(source, len(samples))
    for sample, level in zip(samples, levels):
        sample.audio = float(level)
    _mark_bad(samples)
    _score(samples)
    return samples


def _jitter(samples: list[Sample]) -> None:
    """Shake is the part of the camera path that a smooth pan would not explain."""
    if len(samples) < 3:
        return
    path = np.cumsum(np.array([getattr(s, "shift", (0, 0)) for s in samples]), axis=0)
    kernel = np.ones(7) / 7
    smooth = np.stack([np.convolve(np.pad(path[:, axis], 3, mode="edge"), kernel, mode="valid") for axis in (0, 1)], axis=1)
    deviation = np.linalg.norm(path - smooth, axis=1) / ANALYSIS_WIDTH
    for sample, value in zip(samples, deviation):
        sample.jitter = float(value)


def _mark_bad(samples: list[Sample]) -> None:
    if not samples:
        return
    sharp_ref = float(np.percentile([s.sharp for s in samples if s.luma >= DARK_LUMA] or [0], 75))
    blur_limit = max(BLUR_FLOOR, BLUR_RELATIVE * sharp_ref)
    idle_n = int(IDLE_SECONDS * ANALYSIS_FPS)
    for index, sample in enumerate(samples):
        if sample.luma < DARK_LUMA:
            sample.bad.append("dark")
        if sample.sharp < blur_limit:
            sample.bad.append("blurry")
        near = samples[max(0, index - 2) : index + 3]
        if len(near) >= 3 and np.median([s.jitter for s in near]) > SHAKE_JITTER:
            sample.bad.append("shaky")
    # idle: a stretch where nothing moves
    run = 0
    for index, sample in enumerate(samples):
        run = run + 1 if sample.motion < IDLE_MOTION and index > 0 else 0
        if run >= idle_n:
            for item in samples[index - run + 1 : index + 1]:
                if "idle" not in item.bad:
                    item.bad.append("idle")


def _score(samples: list[Sample]) -> None:
    if not samples:
        return
    loud = np.array([s.audio for s in samples])
    loud = (loud - loud.min()) / (np.ptp(loud) or 1)
    sharp = np.array([s.sharp for s in samples])
    sharp = np.clip(sharp / (np.percentile(sharp, 90) or 1), 0, 1)
    for sample, level, crisp in zip(samples, loud, sharp):
        face_term = min(1.0, len(sample.faces) / 3) * 0.6 + min(1.0, sample.face_area / 0.03) * 0.4
        motion_term = float(np.exp(-((sample.motion - 7.0) ** 2) / (2 * 6.0**2)))
        sample.score = 0.38 * face_term + 0.17 * sample.smile + 0.2 * motion_term + 0.13 * level + 0.12 * crisp


@dataclass
class Moment:
    source: Source
    start: float
    beats: int
    score: float
    shot: int
    faces: list[tuple[float, float, float]]  # (cx, cy, weight) in 0..1 of the source frame
    luma: float = 128.0

    @property
    def seconds(self) -> float:
        return self.beats * BEAT


def _windows(source: Source, samples: list[Sample], beats: int, transition: float) -> list[Moment]:
    need = beats * BEAT + transition
    n = int(np.ceil(need * ANALYSIS_FPS))
    found = []
    step = max(1, int(0.5 * ANALYSIS_FPS))
    for start in range(0, max(0, len(samples) - n + 1), step):
        chunk = samples[start : start + n]
        if any(s.bad for s in chunk) or chunk[0].shot != chunk[-1].shot:
            continue
        faces = []
        frame_h = ANALYSIS_WIDTH * source.height / source.width
        for s in chunk:
            for face in s.faces:
                x, y, w, h = face["bbox"]
                # Framing follows confident, reasonably sized faces only, so a hand or a logo cannot steer the crop.
                if face.get("score", 1) >= 0.85 and w >= ANALYSIS_WIDTH * 0.025:
                    faces.append(((x + w / 2) / ANALYSIS_WIDTH, (y + h / 2) / frame_h, w * h))
        found.append(
            Moment(source, chunk[0].time, beats, float(np.mean([s.score for s in chunk])), chunk[0].shot, faces,
                   luma=float(np.mean([s.luma for s in chunk])))
        )
    return found


def choose(
    analysed: list[tuple[Source, list[Sample]]],
    *,
    target_seconds: float,
    transition: float,
    per_shot: int = 2,
) -> list[Moment]:
    """Best non-overlapping windows, then put back in filming order."""
    candidates: list[Moment] = []
    for source, samples in analysed:
        for beats in (6, 4):
            candidates.extend(_windows(source, samples, beats, transition))
    candidates.sort(key=lambda m: (-(m.score + (0.04 if m.beats == 6 else 0))))
    # Every clip that has a usable moment is represented once before the best of the rest fill the film.
    firsts = []
    for order in sorted({m.source.order for m in candidates}):
        best = next(m for m in candidates if m.source.order == order)
        if best.score >= MIN_REPRESENTATIVE:
            firsts.append(best)
    candidates = firsts + [m for m in candidates if m not in firsts]
    chosen: list[Moment] = []
    total = 0.0
    used_shots: dict[tuple[int, int], int] = {}
    per_source: dict[int, float] = {}
    cap = max(target_seconds * 0.4, 8.0)
    for moment in candidates:
        if total >= target_seconds:
            break
        key = (moment.source.order, moment.shot)
        if used_shots.get(key, 0) >= per_shot:
            continue
        if per_source.get(moment.source.order, 0) + moment.seconds > cap:
            continue
        clash = any(
            other.source.order == moment.source.order
            and moment.start < other.start + other.seconds + transition + 0.5
            and other.start < moment.start + moment.seconds + transition + 0.5
            for other in chosen
        )
        if clash:
            continue
        chosen.append(moment)
        used_shots[key] = used_shots.get(key, 0) + 1
        per_source[moment.source.order] = per_source.get(moment.source.order, 0) + moment.seconds
        total += moment.seconds
    chosen.sort(key=lambda m: (m.source.order, m.start))
    return chosen


def summary(samples: list[Sample]) -> dict:
    reasons: dict[str, float] = {}
    for sample in samples:
        for reason in sample.bad:
            reasons[reason] = reasons.get(reason, 0) + 1 / ANALYSIS_FPS
    return {
        "samples": len(samples),
        "bad_samples": sum(1 for s in samples if s.bad),
        "dropped_seconds": {k: round(v, 2) for k, v in sorted(reasons.items())},
        "shots": (samples[-1].shot + 1) if samples else 0,
    }
