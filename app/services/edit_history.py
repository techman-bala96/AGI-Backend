"""Load and save the review editor's op list for one album."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "storage" / "edit-documents"


def _path(album_id: int) -> Path:
    return ROOT / f"{album_id}.json"


def load_edits(album_id: int) -> dict:
    path = _path(album_id)
    if not path.exists():
        return {"version": 1, "ops": [], "history": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_edits(album_id: int, ops: list[dict]) -> dict:
    current = load_edits(album_id)
    history = list(current.get("history") or [])
    history.append({"at": datetime.now(timezone.utc).isoformat(), "ops": current.get("ops") or []})
    document = {"version": 1, "ops": ops, "history": history[-50:]}
    path = _path(album_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return document
