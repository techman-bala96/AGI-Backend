"""Cut an event film from camera footage.

Dark, blurry, shaky, idle, and eyes-closed stretches are removed. What remains
is ordered with the event story, faded, and laid on a beat of music this
package synthesizes. Still photographs are not accepted.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.services.ai.yunet_faces import detect_faces

_STILL = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic"}
_BEAT = 0.5  # 120 bpm


def _story(event: str) -> list[str]:
    path = Path(__file__).resolve().parents[1] / "data" / "event_shot_taxonomy.json"
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    chapters = (payload.get("events") or {}).get(event, {}).get("chapters") or []
    return [chapter.get("shot_type") or "" for chapter in chapters]


def _probe_duration(path: Path) -> float:
    probe = shutil.which("ffprobe")
    if probe is None:
        raise RuntimeError("ffprobe is not installed.")
    result = subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(json.loads(result.stdout)["format"]["duration"])


def _sample_frames(footage: Path, directory: Path, fps: float = 4.0) -> list[tuple[float, np.ndarray]]:
    directory.mkdir(parents=True, exist_ok=True)
    pattern = directory / "frame_%04d.jpg"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(footage), "-vf", f"fps={fps},scale=640:-2", "-q:v", "3", str(pattern)],
        check=True,
        capture_output=True,
    )
    frames = []
    for index, path in enumerate(sorted(directory.glob("frame_*.jpg"))):
        image = cv2.imread(str(path))
        if image is not None:
            frames.append((index / fps, image))
    return frames


def _moment(image: np.ndarray, faces: list[dict], motion: float) -> str:
    bright = image.mean()
    lower = image[int(image.shape[0] * 0.45) :, :, :]
    blue, green, red = cv2.split(lower)
    spots = ((red > 220) & (green > 150) & (blue < 160)).astype(np.uint8)
    _count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(spots)
    candles = sum(1 for index in range(1, len(stats)) if 6 <= int(stats[index, cv2.CC_STAT_AREA]) <= 60)
    count = len(faces)
    if candles >= 5 and count >= 1:
        return "cake_cutting"
    if count >= 3:
        return "group_photo"
    if count == 2:
        return "couple_portrait"
    if count == 1 and motion < 12:
        return "portrait"
    if count >= 1 and motion >= 12:
        return "ritual_shot"
    if bright > 90:
        return "venue"
    return "candid"


def _score_frames(frames: list[tuple[float, np.ndarray]]) -> list[dict]:
    previous = None
    rows = []
    for time, image in frames:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        luma = float(gray.mean())
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        motion = 0.0 if previous is None else float(cv2.absdiff(gray, previous).mean())
        previous = gray
        faces = detect_faces(image)
        eyes = [face["eye_open"] for face in faces]
        smile = float(np.mean([face["smile"] for face in faces])) if faces else 0.0
        eye = float(np.mean(eyes)) if eyes else None
        rows.append(
            {
                "time": time,
                "luma": luma,
                "blur": blur,
                "motion": motion,
                "faces": len(faces),
                "face_cx": (faces[0]["bbox"][0] + faces[0]["bbox"][2] / 2) / image.shape[1] if faces else None,
                "face_height": max((face["bbox"][3] for face in faces), default=0.0),
                "eye_open": eye,
                "smile": smile,
                "moment": _moment(image, faces, motion),
            }
        )
    return rows


def _mark_bad(rows: list[dict]) -> None:
    for index, row in enumerate(rows):
        reasons = []
        if row["luma"] < 38:
            reasons.append("dark")
        if row["blur"] < 18:
            reasons.append("blurry")
        face_height = row.get("face_height") or 0
        if row["eye_open"] is not None and row["faces"] and face_height >= 70 and row["eye_open"] < 0.12:
            reasons.append("eyes_closed")
        window = rows[max(0, index - 3) : index + 1]
        centers = [item["face_cx"] for item in window if item["face_cx"] is not None]
        jumped = len(centers) >= 2 and max(centers) - min(centers) > 0.28
        if len(window) >= 4 and all(item["motion"] > 22 for item in window) and (jumped or all(item["faces"] == 0 for item in window)):
            reasons.append("shaky")
        idle = rows[max(0, index - 5) : index + 1]
        if len(idle) >= 6 and all(item["motion"] < 3.5 and item["faces"] == 0 for item in idle):
            reasons.append("idle")
        row["bad"] = reasons


def _keep_ranges(rows: list[dict], step: float) -> list[dict]:
    ranges = []
    start = None
    moment = None
    for row in rows:
        if row["bad"]:
            if start is not None:
                ranges.append({"start": start, "end": row["time"], "moment": moment})
                start = None
            continue
        if start is None:
            start = row["time"]
            moment = row["moment"]
        elif row["moment"] != moment and row["time"] - start > 0.8:
            ranges.append({"start": start, "end": row["time"], "moment": moment})
            start = row["time"]
            moment = row["moment"]
    if start is not None and rows:
        ranges.append({"start": start, "end": rows[-1]["time"] + step, "moment": moment})
    return [item for item in ranges if item["end"] - item["start"] >= 0.6]


_EVENT_MOMENTS = {
    "birthday": {"cake_cutting", "group_photo", "candid"},
}


def _order(event: str, ranges: list[dict]) -> list[dict]:
    allowed = _EVENT_MOMENTS.get(event)
    if allowed is not None:
        ranges = [item for item in ranges if item["moment"] in allowed]
    story = _story(event)

    def rank(item):
        try:
            return story.index(item["moment"])
        except ValueError:
            return len(story) + 1

    return sorted(ranges, key=lambda item: (rank(item), item["start"]))


def _snap(ranges: list[dict]) -> list[dict]:
    snapped = []
    for item in ranges:
        length = item["end"] - item["start"]
        beats = max(1, int(length / _BEAT))
        end = item["start"] + beats * _BEAT
        snapped.append({**item, "end": min(end, item["end"]) if end - item["start"] >= _BEAT else item["end"]})
    return snapped


def _write_bed(path: Path, seconds: float) -> None:
    rate = 44100
    count = int(max(seconds, 1.0) * rate)
    time = np.arange(count) / rate
    pad = 0.22 * np.sin(2 * np.pi * 196 * time) + 0.12 * np.sin(2 * np.pi * 247 * time)
    kick = np.zeros(count)
    beat = int(_BEAT * rate)
    envelope_n = int(0.12 * rate)
    envelope = np.exp(-np.arange(envelope_n) / (0.03 * rate))
    tone = np.sin(2 * np.pi * 55 * np.arange(envelope_n) / rate) * envelope
    for start in range(0, count - envelope_n, beat):
        kick[start : start + envelope_n] += 0.35 * tone
    audio = np.clip(pad + kick, -1, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes((audio * 32767).astype(np.int16).tobytes())


def _card(path: Path, lines: list[str], size: tuple[int, int], seconds: float = 2.4) -> None:
    width, height = size
    folder = path.parent / f"{path.stem}-frames"
    folder.mkdir(parents=True, exist_ok=True)
    frames = max(8, int(seconds * 24))
    for index in range(frames):
        image = Image.new("RGB", size, (92, 64, 42))
        draw = ImageDraw.Draw(image)
        font_path = "/usr/share/fonts/truetype/macos/Inter-Bold.ttf"
        title_font = ImageFont.truetype(font_path, max(36, height // 14))
        body_font = ImageFont.truetype(font_path, max(22, height // 22))
        alpha = min(1.0, index / 8)
        ink = tuple(int(250 * alpha) for _ in range(3))
        y = height // 2 - (height // 10) * len(lines) // 2
        for number, line in enumerate(lines):
            font = title_font if number == 0 else body_font
            box = draw.textbbox((0, 0), line, font=font)
            draw.text(((width - (box[2] - box[0])) // 2, y), line, fill=ink, font=font)
            y += (box[3] - box[1]) + height // 28
        image.save(folder / f"{index:04d}.jpg", quality=85)
    subprocess.run(
        ["ffmpeg", "-y", "-framerate", "24", "-i", str(folder / "%04d.jpg"), "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
        capture_output=True,
    )


def _content_crop(footage: Path, start: float, duration: float) -> str:
    """Drop baked-in black bars so a portrait is not left floating in black."""
    probe = subprocess.run(
        [
            "ffmpeg", "-ss", f"{start:.3f}", "-t", f"{min(duration, 1.0):.3f}", "-i", str(footage),
            "-vf", "cropdetect=limit=24:round=2", "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    crop = None
    for line in probe.stderr.splitlines():
        if "crop=" in line:
            crop = line.rsplit("crop=", 1)[-1].split(" ")[0].strip()
    return crop or ""


def _cut(footage: Path, ranges: list[dict], folder: Path, size: tuple[int, int]) -> list[Path]:
    clips = []
    folder.mkdir(parents=True, exist_ok=True)
    width, height = size
    for index, item in enumerate(ranges):
        target = folder / f"keep-{index:02d}.mp4"
        duration = max(0.4, item["end"] - item["start"])
        crop = _content_crop(footage, item["start"], duration)
        crop_filter = f"crop={crop}," if crop else ""
        completed = subprocess.run(
            [
                "ffmpeg", "-y",
                "-ss", f"{item['start']:.3f}", "-t", f"{duration:.3f}", "-i", str(footage),
                "-vf", (
                    "setpts=PTS-STARTPTS,"
                    f"{crop_filter}"
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
                    "colorlevels=romin=0.14:gomin=0.14:bomin=0.14"
                ),
                "-an", "-pix_fmt", "yuv420p", str(target),
            ],
            capture_output=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.decode()[-800:])
        clips.append(target)
    return clips


def _concat(clips: list[Path], output: Path) -> None:
    """Join clips directly. A fade-to-black between segments leaves a black gap, so it is not used."""
    listing = output.with_suffix(".txt")
    listing.write_text("".join(f"file '{clip}'\n" for clip in clips), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output)],
        check=True,
        capture_output=True,
    )


def _mix(video: Path, bed: Path, output: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video), "-i", str(bed),
            "-filter_complex", "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[a]",
            "-map", "0:v", "-map", "[a]", "-shortest", "-c:v", "copy", "-c:a", "aac", str(output),
        ],
        check=True,
        capture_output=True,
    )


def render_event_film(
    footage: Path,
    output: Path,
    *,
    event: str,
    people: str,
    venue: str,
    date: str,
    aspect: str = "16:9",
    progress=None,
) -> dict:
    """Render one film. aspect is 16:9 or 9:16. progress(fraction, message) is optional."""
    def report(fraction: float, message: str) -> None:
        if progress is not None:
            progress(fraction, message)

    suffix = footage.suffix.lower()
    if suffix in _STILL:
        raise ValueError("Event video is cut from footage. A still photograph cannot be the source.")
    if not footage.exists():
        raise FileNotFoundError(str(footage))
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed.")
    size = (1280, 720) if aspect == "16:9" else (720, 1280)
    work = output.parent / f"{output.stem}-work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    report(0.05, "reading the footage")
    frames = _sample_frames(footage, work / "frames")
    if not frames:
        raise RuntimeError("The footage has no frames.")
    report(0.35, "scoring faces, blur, shake, and idle time")
    rows = _score_frames(frames)
    _mark_bad(rows)
    step = frames[1][0] - frames[0][0] if len(frames) > 1 else 0.25
    kept = _snap(_order(event, _keep_ranges(rows, step)))
    report(0.6, f"keeping {len(kept)} moments")
    if not kept:
        raise RuntimeError("Every part of the footage was dark, blurry, shaky, idle, or eyes-closed.")
    clips = _cut(footage, kept, work / "clips", size)
    report(0.75, "writing the title and the end card")
    title = work / "title.mp4"
    end = work / "end.mp4"
    _card(title, [event.replace("_", " ").title(), people, venue, date], size)
    _card(end, ["Thank you", people], size, seconds=1.8)
    silent = work / "silent.mp4"
    _concat([title, *clips, end], silent)
    duration = _probe_duration(silent)
    bed = work / "bed.wav"
    _write_bed(bed, duration + 1)
    report(0.9, "mixing the music and normalising loudness")
    output.parent.mkdir(parents=True, exist_ok=True)
    _mix(silent, bed, output)
    removed = sorted({reason for row in rows for reason in row["bad"]})
    report(1.0, "done")
    return {
        "path": str(output),
        "bytes": output.stat().st_size,
        "aspect": aspect,
        "kept": kept,
        "removed_reasons": removed,
        "sampled_frames": len(rows),
        "bad_frames": sum(1 for row in rows if row["bad"]),
        "duration": _probe_duration(output),
    }
