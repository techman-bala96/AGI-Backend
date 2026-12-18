"""Durable thread-safe project store & ephemeral raw cache management for Album Intelligence Video Studio."""
from __future__ import annotations

import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .video_themes import get_event_profile

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
STUDIO_ROOT = _BACKEND_ROOT / "storage" / "video_studio"
_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def project_dir(project_id: str) -> Path:
    safe_id = "".join(c for c in project_id if c.isalnum() or c in "-_")
    if not safe_id:
        raise ValueError("Invalid project ID")
    return STUDIO_ROOT / safe_id


def _meta_path(project_id: str) -> Path:
    return project_dir(project_id) / "project.json"


def create_project(payload: dict[str, Any]) -> dict[str, Any]:
    event_type = (payload.get("event_type") or "wedding").strip().lower()
    profile = get_event_profile(event_type)
    project_id = f"vs_{uuid.uuid4().hex[:12]}"
    pdir = project_dir(project_id)
    for sub in ("raw", "thumbs", "work", "output", "music"):
        (pdir / sub).mkdir(parents=True, exist_ok=True)

    now = _now_iso()
    project: dict[str, Any] = {
        "id": project_id,
        "title": (payload.get("title") or "Untitled Film").strip(),
        "event_type": profile["id"],
        "event_date": (payload.get("event_date") or "").strip(),
        "venue": (payload.get("venue") or "").strip(),
        "theme_id": (payload.get("theme_id") or profile["default_theme"]).strip(),
        "film_mode": (payload.get("film_mode") or "highlight").strip(),
        "aspect_ratio": (payload.get("aspect_ratio") or "16:9").strip(),
        "music_id": (payload.get("music_id") or profile["default_music"]).strip(),
        "director": {
            "letterbox": False,
            "grade_intensity": "cinematic",
            "music_volume": None,
            "original_audio_volume": None,
            "export_quality": "720p",
        },
        "custom_music_path": None,
        "custom_music_name": None,
        "album_id": payload.get("album_id"),
        "status": "draft",  # draft | importing | analyzing | rendering | ready | error
        "progress": 0,
        "stage": "Add raw footage or paste a Google Drive link to begin",
        "error": None,
        "clips": [],
        "timeline": {"shots": [], "dropped_count": 0, "chapters": profile["chapters"], "estimated_duration_s": 0.0},
        "output": None,
        "metrics": {},
        "raw_cleaned": False,
        "created_at": now,
        "updated_at": now,
    }
    save_project(project)
    return project


def save_project(project: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        project["updated_at"] = _now_iso()
        path = _meta_path(project["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(project, indent=2), encoding="utf-8")
        tmp.replace(path)
        return project


def load_project(project_id: str) -> dict[str, Any] | None:
    with _LOCK:
        path = _meta_path(project_id)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None


def update_project(project_id: str, **updates: Any) -> dict[str, Any] | None:
    with _LOCK:
        proj = load_project(project_id)
        if proj is None:
            return None
        proj.update(updates)
        return save_project(proj)


def list_projects() -> list[dict[str, Any]]:
    with _LOCK:
        if not STUDIO_ROOT.exists():
            return []
        items: list[dict[str, Any]] = []
        for meta in STUDIO_ROOT.glob("*/project.json"):
            try:
                items.append(json.loads(meta.read_text(encoding="utf-8")))
            except Exception:
                continue
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return items


def delete_project(project_id: str) -> bool:
    with _LOCK:
        pdir = project_dir(project_id)
        if not pdir.exists():
            return False
        shutil.rmtree(pdir, ignore_errors=True)
        return True


def clean_raw_cache(project_id: str) -> dict[str, Any]:
    """Delete ephemeral raw clips & work intermediates to keep server storage lean."""
    with _LOCK:
        pdir = project_dir(project_id)
        freed = 0
        for sub in ("raw", "work"):
            target = pdir / sub
            if target.exists():
                for f in target.rglob("*"):
                    if f.is_file():
                        freed += f.stat().st_size
                shutil.rmtree(target, ignore_errors=True)
                target.mkdir(parents=True, exist_ok=True)
        proj = load_project(project_id)
        if proj:
            proj["raw_cleaned"] = True
            save_project(proj)
        return {"project_id": project_id, "freed_bytes": freed, "raw_cleaned": True}
