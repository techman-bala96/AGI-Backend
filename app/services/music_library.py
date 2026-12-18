"""Royalty-free studio BGM beds & beat-grid helpers for Album Intelligence."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent / "static" / "music"


def _load_library() -> list[dict[str, Any]]:
    return json.loads((ROOT / "library.json").read_text(encoding="utf-8"))


def tracks(event: str | None = None) -> list[dict[str, Any]]:
    rows = _load_library()
    slug = (event or "").lower().replace("_", "-")

    def pack(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "file": str(ROOT / row["file"])}

    if not slug:
        return [pack(row) for row in rows]
    matched = [row for row in rows if slug in row.get("events", [])]
    return [pack(row) for row in (matched or rows[:1])]


def studio_tracks(event: str | None = None) -> list[dict[str, Any]]:
    rows = [row for row in _load_library() if row.get("studio")]
    if not rows:
        return tracks(event)
    slug = (event or "").lower().replace("_", "-")

    def pack(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "mood": row.get("mood", "Cinematic"),
            "bpm": int(row.get("bpm", 90)),
            "duration_s": float(row.get("duration_s", 24.0)),
            "events": row.get("events", []),
            "file": str(ROOT / row["file"]),
            "stream_url": f"/api/v1/video-studio/music/{row['id']}/stream",
        }

    packed = [pack(row) for row in rows]
    if not slug:
        return packed
    # Return all studio tracks, with event-matched ones first
    matched = [r for r in packed if slug in r["events"]]
    others = [r for r in packed if slug not in r["events"]]
    return matched + others


def track_for(event: str | None) -> dict[str, Any] | None:
    found = tracks(event)
    return found[0] if found else None


def track_by_id(track_id: str) -> dict[str, Any] | None:
    for row in _load_library():
        if row["id"] == track_id:
            return {**row, "file": str(ROOT / row["file"])}
    return None


def beat_duration(bpm: int | float | None) -> float:
    b = float(bpm or 90)
    if b < 50 or b > 180:
        b = 90.0
    return 60.0 / b


def snap_duration_to_beats(seconds: float, bpm: int | float | None, min_s: float = 2.0, max_s: float = 18.0) -> float:
    """Snap a shot duration cleanly to a 2-beat or 4-beat musical boundary."""
    beat_s = beat_duration(bpm)
    step = beat_s * 2.0  # half-bar musical boundary
    snapped = round(seconds / step) * step
    snapped = max(min_s, min(max_s, snapped))
    return round(snapped, 2)
