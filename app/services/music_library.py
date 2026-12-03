"""Royalty-free beds shipped with the studio. Sources are recorded in library.json."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "static" / "music"


def tracks(event: str | None = None) -> list[dict]:
    rows = json.loads((ROOT / "library.json").read_text())
    slug = (event or "").lower().replace("_", "-")

    def pack(row: dict) -> dict:
        return {**row, "file": str(ROOT / row["file"])}

    if not slug:
        return [pack(row) for row in rows]
    matched = [row for row in rows if slug in row["events"]]
    return [pack(row) for row in (matched or rows[:1])]


def track_for(event: str | None) -> dict | None:
    found = tracks(event)
    return found[0] if found else None


def track_by_id(track_id: str) -> dict | None:
    for row in json.loads((ROOT / "library.json").read_text()):
        if row["id"] == track_id:
            return {**row, "file": str(ROOT / row["file"])}
    return None
