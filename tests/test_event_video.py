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
FRIENDS = Path("/agent/repos/ATU-Backend/fixtures/spread_library/sample_images/gen-bt-04-friends.jpg")
FAMILY = Path("/agent/repos/ATU-Backend/fixtures/spread_library/sample_images/gen-bt-02-family.jpg")
CAKE = Path("/agent/repos/ATU-Backend/fixtures/spread_library/sample_images/gen-bt-03-cake.jpg")


def _run(command: list[str]) -> None:
    completed = subprocess.run(command, capture_output=True)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr.decode()[-1500:])


def _clip(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    motion = Path(__file__).resolve().parent / "fixtures" / "motion"
    friends = motion / "motion-friends-1.jpg"
    cake = motion / "motion-cake-1.jpg"
    if not friends.exists() or not cake.exists():
        raise FileNotFoundError(friends)
    fill = "scale=640:360:force_original_aspect_ratio=increase,crop=640:360"
    parts = []
    dark = folder / "dark.mp4"
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=1.2", "-pix_fmt", "yuv420p", str(dark)])
    parts.append(dark)
    blur = folder / "blur.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(friends), "-vf", f"{fill},boxblur=18:4", "-t", "1.2", "-pix_fmt", "yuv420p", str(blur)])
    parts.append(blur)
    group = folder / "friends.mp4"
    _run(["ffmpeg", "-y", "-stream_loop", "2", "-framerate", "8", "-i", str(motion / "motion-friends-%d.jpg"), "-vf", fill, "-t", "2.2", "-pix_fmt", "yuv420p", str(group)])
    parts.append(group)
    cake_clip = folder / "cake.mp4"
    _run(["ffmpeg", "-y", "-stream_loop", "2", "-framerate", "8", "-i", str(motion / "motion-cake-%d.jpg"), "-vf", fill, "-t", "2.2", "-pix_fmt", "yuv420p", str(cake_clip)])
    parts.append(cake_clip)
    listing = folder / "list.txt"
    listing.write_text("".join(f"file '{part}'\n" for part in parts), encoding="utf-8")
    footage = folder / "footage.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(footage)])
    return footage


def test_yunet_sees_an_open_eye_and_a_closed_one():
    image = cv2.imread(str(FRIENDS))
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
    if not (Path(__file__).resolve().parent / "fixtures" / "motion" / "motion-friends-1.jpg").exists():
        pytest.skip("motion frames are not on disk")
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
    assert film["kept"]
    assert {item["moment"] for item in film["kept"]} <= {"cake_cutting", "group_photo", "candid"}
    detect = subprocess.run(
        ["ffmpeg", "-i", film["path"], "-vf", "blackdetect=d=0.2:pic_th=0.10", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    black_lines = [line for line in detect.stderr.splitlines() if "black_start" in line]
    assert not black_lines, black_lines
    probe = tmp_path / "mid.jpg"
    subprocess.run(
        ["ffmpeg", "-y", "-ss", "3.2", "-i", film["path"], "-frames:v", "1", str(probe)],
        check=True,
        capture_output=True,
    )
    import numpy as np
    from PIL import Image
    assert float(np.asarray(Image.open(probe).convert("L")).mean()) > 40
    sequence = tmp_path / "seq"
    sequence.mkdir()
    subprocess.run(["ffmpeg", "-y", "-i", film["path"], "-vf", "fps=4", str(sequence / "f%03d.jpg")], check=True, capture_output=True)
    previous = None
    peak = 0.0
    for path in sorted(sequence.glob("f*.jpg")):
        current = np.asarray(Image.open(path).convert("L"), dtype=float)
        if previous is not None:
            peak = max(peak, float(np.abs(current - previous).mean()))
        previous = current
    assert peak > 15, peak
    assert Path(film["path"]).stat().st_size > 1000
    assert Path(tall["path"]).stat().st_size > 1000
    assert notes and notes[-1][0] == 1.0
    print(f"RENDER 16:9 {wide_seconds:.2f}s  9:16 {tall_seconds:.2f}s  kept {film['kept']}  removed {film['removed_reasons']}")
    with pytest.raises(ValueError):
        render_event_film(FRIENDS, tmp_path / "nope.mp4", event="birthday", people="", venue="", date="")
