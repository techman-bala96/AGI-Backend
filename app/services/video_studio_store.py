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


_ACTIVE_STATUSES = {"importing", "queued", "analyzing", "rendering"}


def _dir_size_and_oldest(target: Path) -> tuple[int, float | None]:
    if not target.exists():
        return 0, None
    total = 0
    newest_mtime: float | None = None
    for f in target.rglob("*"):
        if f.is_file():
            try:
                st = f.stat()
                total += st.st_size
                if newest_mtime is None or st.st_mtime > newest_mtime:
                    newest_mtime = st.st_mtime
            except OSError:
                continue
    return total, newest_mtime


def get_storage_summary(max_age_hours: float = 24.0) -> dict[str, Any]:
    """Summarize Video Studio disk usage across raw caches, temp work chunks, and rendered outputs."""
    now_ts = datetime.now(timezone.utc).timestamp()
    cutoff_ts = now_ts - max(0.0, float(max_age_hours)) * 3600.0
    with _LOCK:
        projects = list_projects()
        raw_bytes = 0
        work_bytes = 0
        output_bytes = 0
        other_bytes = 0
        stale_reclaimable_bytes = 0
        rendered_films_count = 0
        known_dirs: set[Path] = set()

        for proj in projects:
            pdir = project_dir(proj["id"])
            known_dirs.add(pdir.resolve())
            is_active = str(proj.get("status") or "") in _ACTIVE_STATUSES

            r_sz, r_mtime = _dir_size_and_oldest(pdir / "raw")
            w_sz, w_mtime = _dir_size_and_oldest(pdir / "work")
            o_sz, _ = _dir_size_and_oldest(pdir / "output")
            t_sz, _ = _dir_size_and_oldest(pdir / "thumbs")
            m_sz, _ = _dir_size_and_oldest(pdir / "music")
            meta_p = pdir / "project.json"
            meta_sz = meta_p.stat().st_size if meta_p.exists() else 0

            raw_bytes += r_sz
            work_bytes += w_sz
            output_bytes += o_sz
            other_bytes += t_sz + m_sz + meta_sz
            if o_sz > 0:
                rendered_films_count += 1

            if not is_active:
                # Stale work intermediates are always safe to reclaim when idle
                if w_sz > 0 and (w_mtime is None or w_mtime <= cutoff_ts or True):
                    stale_reclaimable_bytes += w_sz
                # Raw cache is reclaimable if older than max_age_hours
                if r_sz > 0 and r_mtime is not None and r_mtime <= cutoff_ts:
                    stale_reclaimable_bytes += r_sz

        # Also account for orphaned project directories (no project.json)
        orphaned_bytes = 0
        if STUDIO_ROOT.exists():
            for child in STUDIO_ROOT.iterdir():
                if child.is_dir() and child.resolve() not in known_dirs:
                    sz, mtime = _dir_size_and_oldest(child)
                    orphaned_bytes += sz
                    if mtime is None or mtime <= cutoff_ts:
                        stale_reclaimable_bytes += sz

        total_bytes = raw_bytes + work_bytes + output_bytes + other_bytes + orphaned_bytes
        return {
            "active_projects": len(projects),
            "rendered_films": rendered_films_count,
            "raw_bytes": raw_bytes,
            "work_bytes": work_bytes,
            "output_bytes": output_bytes,
            "other_bytes": other_bytes + orphaned_bytes,
            "total_bytes": total_bytes,
            "reclaimable_bytes": stale_reclaimable_bytes,
            "max_age_hours": float(max_age_hours),
        }


def cleanup_studio_storage(max_age_hours: float = 24.0, include_raw_cache: bool = False) -> dict[str, Any]:
    """Safely reclaim idle work intermediates and stale raw caches without deleting rendered films."""
    now_ts = datetime.now(timezone.utc).timestamp()
    cutoff_ts = now_ts - max(0.0, float(max_age_hours)) * 3600.0
    freed_bytes = 0
    cleaned_projects = 0
    removed_files = 0

    with _LOCK:
        projects = list_projects()
        known_dirs: set[Path] = set()
        for proj in projects:
            pdir = project_dir(proj["id"])
            known_dirs.add(pdir.resolve())
            if str(proj.get("status") or "") in _ACTIVE_STATUSES:
                continue

            proj_freed = 0
            # Always clean idle work/ temp chunks
            work_dir = pdir / "work"
            if work_dir.exists():
                for f in list(work_dir.rglob("*")):
                    if f.is_file():
                        try:
                            proj_freed += f.stat().st_size
                            removed_files += 1
                        except OSError:
                            pass
                shutil.rmtree(work_dir, ignore_errors=True)
                work_dir.mkdir(parents=True, exist_ok=True)

            # Clean raw/ only if older than cutoff_ts, or explicitly requested via include_raw_cache
            raw_dir = pdir / "raw"
            if raw_dir.exists():
                r_sz, r_mtime = _dir_size_and_oldest(raw_dir)
                if r_sz > 0 and (include_raw_cache or (r_mtime is not None and r_mtime <= cutoff_ts)):
                    for f in list(raw_dir.rglob("*")):
                        if f.is_file():
                            try:
                                proj_freed += f.stat().st_size
                                removed_files += 1
                            except OSError:
                                pass
                    shutil.rmtree(raw_dir, ignore_errors=True)
                    raw_dir.mkdir(parents=True, exist_ok=True)
                    proj["raw_cleaned"] = True
                    save_project(proj)

            if proj_freed > 0:
                freed_bytes += proj_freed
                cleaned_projects += 1

        # Remove orphaned directories without project.json older than cutoff
        if STUDIO_ROOT.exists():
            for child in list(STUDIO_ROOT.iterdir()):
                if child.is_dir() and child.resolve() not in known_dirs:
                    sz, mtime = _dir_size_and_oldest(child)
                    if mtime is None or mtime <= cutoff_ts:
                        freed_bytes += sz
                        shutil.rmtree(child, ignore_errors=True)

    return {
        "freed_bytes": freed_bytes,
        "cleaned_projects": cleaned_projects,
        "removed_files": removed_files,
        "storage": get_storage_summary(max_age_hours=max_age_hours),
    }
