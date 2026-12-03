"""The event film removes bad footage and keeps moments where a face is actually visible."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.services.ai.yunet_faces import detect_faces
from app.services.event_video import render_event_film

ROOT = Path(__file__).resolve().parents[1]
GROOM = Path("/opt/cursor/artifacts/assets/gen-fullhead-wedding-groom-tuxedo.jpg")
FRIENDS = Path("/opt/cursor/artifacts/assets/gen-fullhead-birthday-friends-bright.jpg")
CAKE = Path("/opt/cursor/artifacts/assets/gen-fullhead-birthday-cake.jpg")


def _run(command: list[str]) -> None:
    completed = subprocess.run(command, capture_output=True)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr.decode()[-1500:])


def _clip(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    parts = []
    dark = folder / "dark.mp4"
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=2", "-pix_fmt", "yuv420p", str(dark)])
    parts.append(dark)
    blur = folder / "blur.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(GROOM), "-vf", "scale=640:360,boxblur=20:4", "-t", "2", "-pix_fmt", "yuv420p", str(blur)])
    parts.append(blur)
    shake = folder / "shake.mp4"
    _run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(GROOM),
        "-vf", "scale=900:500,crop=640:360:x='40+80*abs(sin(12*t))':y='30+40*abs(sin(18*t))'",
        "-t", "2", "-pix_fmt", "yuv420p", str(shake),
    ])
    parts.append(shake)
    idle = folder / "idle.mp4"
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x886655:s=640x360:d=2", "-pix_fmt", "yuv420p", str(idle)])
    parts.append(idle)
    good = folder / "good.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(GROOM), "-vf", "scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2", "-t", "4", "-pix_fmt", "yuv420p", str(good)])
    parts.append(good)
    group = folder / "group.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(FRIENDS), "-vf", "scale=640:360", "-t", "3", "-pix_fmt", "yuv420p", str(group)])
    parts.append(group)
    cake = folder / "cake.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(CAKE), "-vf", "scale=640:360", "-t", "3", "-pix_fmt", "yuv420p", str(cake)])
    parts.append(cake)
    listing = folder / "list.txt"
    listing.write_text("".join(f"file '{part}'\n" for part in parts), encoding="utf-8")
    footage = folder / "footage.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(footage)])
    return footage


def test_yunet_sees_an_open_eye_and_a_closed_one():
    image = cv2.imread(str(GROOM))
    faces = detect_faces(image)
    assert faces, "YuNet did not find the groom"
    open_score = faces[0]["eye_open"]
    closed = image.copy()
    x, y, w, h = [int(v) for v in faces[0]["bbox"]]
    radius = max(8, int(h * 0.07))
    for index in (0, 1):
        cx = int(faces[0]["eyes"][2 * index])
        cy = int(faces[0]["eyes"][2 * index + 1])
        cv2.rectangle(closed, (cx - radius, cy - radius // 2), (cx + radius, cy + radius // 2), (150, 130, 120), -1)
    closed_faces = detect_faces(closed)
    assert closed_faces
    assert open_score > closed_faces[0]["eye_open"]


def test_film_removes_bad_footage_and_keeps_faces(tmp_path: Path):
    if not GROOM.exists() or not FRIENDS.exists() or not CAKE.exists():
        pytest.skip("full-head sample stills are not on disk")
    footage = _clip(tmp_path / "src")
    notes = []
    started = time.perf_counter()
    film = render_event_film(
        footage,
        tmp_path / "highlight-16x9.mp4",
        event="birthday",
        people="Asha and her family",
        venue="The garden house",
        date="12 March 2026",
        aspect="16:9",
        progress=lambda fraction, message: notes.append((fraction, message)),
    )
    wide_seconds = time.perf_counter() - started
    started = time.perf_counter()
    tall = render_event_film(
        footage,
        tmp_path / "highlight-9x16.mp4",
        event="birthday",
        people="Asha and her family",
        venue="The garden house",
        date="12 March 2026",
        aspect="9:16",
    )
    tall_seconds = time.perf_counter() - started
    assert film["bad_frames"] > 0
    assert any(reason in film["removed_reasons"] for reason in ("dark", "blurry", "shaky", "idle"))
    assert film["kept"], "no moment was kept"
    assert any(item["moment"] in {"portrait", "group_photo", "cake_cutting", "couple_portrait"} for item in film["kept"])
    detect = subprocess.run(
        ["ffmpeg", "-i", film["path"], "-vf", "blackdetect=d=0.4:pix_th=0.10", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    black_lines = [line for line in detect.stderr.splitlines() if "black_duration" in line]
    assert not black_lines, black_lines
    probe = tmp_path / "mid.jpg"
    subprocess.run(
        ["ffmpeg", "-y", "-ss", "6", "-i", film["path"], "-frames:v", "1", str(probe)],
        check=True,
        capture_output=True,
    )
    import numpy as np
    from PIL import Image
    assert float(np.asarray(Image.open(probe).convert("L")).mean()) > 40
    assert Path(film["path"]).stat().st_size > 1000
    assert Path(tall["path"]).stat().st_size > 1000
    assert notes and notes[-1][0] == 1.0
    print(f"RENDER 16:9 {wide_seconds:.2f}s  9:16 {tall_seconds:.2f}s  kept {film['kept']}  removed {film['removed_reasons']}")
    with pytest.raises(ValueError):
        render_event_film(GROOM, tmp_path / "nope.mp4", event="birthday", people="", venue="", date="")
