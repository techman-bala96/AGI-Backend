"""Assemble an event video from raw footage.

The footage is a video file. ffmpeg copies the pictures into an h264 mp4.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def assemble_event_video(footage: Path, output: Path) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not installed, so an event video cannot be assembled.")
    if not footage.exists():
        raise FileNotFoundError(f"Raw footage was not found at {footage}.")
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [ffmpeg, "-y", "-i", str(footage), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(output)],
        check=True,
        capture_output=True,
    )
    probe = shutil.which("ffprobe")
    streams = 0
    if probe:
        result = subprocess.run(
            [probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "json", str(output)],
            check=True,
            capture_output=True,
            text=True,
        )
        payload = json.loads(result.stdout or "{}")
        streams = len(payload.get("streams") or [])
    return {"path": str(output), "bytes": output.stat().st_size, "video_streams": streams}
