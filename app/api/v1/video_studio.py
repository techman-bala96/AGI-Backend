"""Album Intelligence Video Studio API — raw footage upload, Drive import, smart auto-edit, timeline tweak & HD export."""
from __future__ import annotations

import logging
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from ...services.music_library import studio_tracks, track_by_id
from ...services.video_analyzer import analyze_and_plan_timeline, number_chapters_in_playback_order
from ...services.video_ingest import (
    ALLOWED_AUDIO_EXTS,
    DriveAccessError,
    VideoIngestError,
    extract_thumbnail,
    import_from_drive,
    is_allowed_video_name,
    is_image_name,
    parse_drive_url,
    probe_video,
)
from ...services.video_render_queue import render_queue
from ...services.video_renderer import render_studio_film
from ...services.video_studio_store import (
    clean_raw_cache,
    cleanup_studio_storage,
    create_project,
    delete_project,
    get_storage_summary,
    list_projects,
    load_project,
    project_dir,
    save_project,
    update_project,
)
from ...services.video_themes import (
    ASPECT_RATIOS,
    EVENT_PROFILES,
    FILM_MODES,
    VISUAL_THEMES,
)

logger = logging.getLogger("uvicorn.error")
router = APIRouter()


class CreateProjectIn(BaseModel):
    title: str = Field(default="Our Wedding Film", min_length=1, max_length=140)
    event_type: str = Field(default="wedding")
    event_date: str = Field(default="", max_length=80)
    venue: str = Field(default="", max_length=120)
    theme_id: str | None = None
    film_mode: str = Field(default="highlight")
    aspect_ratio: str = Field(default="16:9")
    music_id: str | None = None
    album_id: int | None = None


class DriveImportIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=1000)


class ShotUpdateIn(BaseModel):
    shot_id: str
    slow_mo: bool | None = None
    included: bool | None = None
    chapter_label: str | None = None
    start_s: float | None = None
    end_s: float | None = None
    speed: float | None = None
    transition: str | None = None


class DirectorIn(BaseModel):
    letterbox: bool | None = None
    grade_intensity: str | None = None
    music_volume: float | None = None
    original_audio_volume: float | None = None
    export_quality: str | None = None


class TimelineUpdateIn(BaseModel):
    title: str | None = None
    event_type: str | None = None
    event_date: str | None = None
    venue: str | None = None
    theme_id: str | None = None
    film_mode: str | None = None
    aspect_ratio: str | None = None
    music_id: str | None = None
    shot_order: list[str] | None = None
    shots: list[ShotUpdateIn] | None = None
    director: DirectorIn | None = None
    rerender: bool = False


class StorageCleanupIn(BaseModel):
    max_age_hours: float = Field(default=24.0, ge=0.0, le=720.0)
    include_raw_cache: bool = False


SPEED_PRESETS = (0.5, 0.68, 1.0)
TRANSITION_STYLES = {"dissolve", "warm_light_leak", "film_fade", "clean_cut"}
GRADE_INTENSITIES = {"natural", "cinematic", "rich_film"}
EXPORT_QUALITIES = {"720p", "1080p"}


def default_director() -> dict[str, Any]:
    return {
        "letterbox": False,
        "grade_intensity": "cinematic",
        "music_volume": None,
        "original_audio_volume": None,
        "export_quality": "720p",
    }


def _public_project(proj: dict[str, Any]) -> dict[str, Any]:
    """Serialize project cleanly for the frontend without leaking raw local filesystem paths."""
    pid = proj["id"]
    clips = []
    for c in proj.get("clips") or []:
        clips.append(
            {
                "id": c["id"],
                "name": c["name"],
                "duration_s": c.get("duration_s", 0.0),
                "width": c.get("width", 0),
                "height": c.get("height", 0),
                "fps": c.get("fps", 30.0),
                "has_audio": c.get("has_audio", False),
                "size_bytes": c.get("size_bytes", 0),
                "source": c.get("source", "upload"),
                "thumb_url": f"/api/v1/video-studio/projects/{pid}/clips/{c['id']}/thumb",
            }
        )

    raw_shots = (proj.get("timeline") or {}).get("shots") or []
    shots = [
        {
            "shot_id": s["shot_id"],
            "clip_id": s["clip_id"],
            "clip_name": s.get("clip_name", ""),
            "start_s": s["start_s"],
            "end_s": s["end_s"],
            "duration_s": s["duration_s"],
            "fps": s.get("fps", 30.0),
            "score": s.get("score", 0.0),
            "face_count": s.get("face_count", 0.0),
            "role": s.get("role", "ceremony"),
            "shot_type": s.get("shot_type", ""),
            "chapter_id": s.get("chapter_id", ""),
            "chapter_number": s.get("chapter_number", "01"),
            "chapter_label": s.get("chapter_label", ""),
            "slow_mo": bool(s.get("slow_mo", False)),
            "speed": float(s["speed"]) if s.get("speed") is not None else (0.68 if s.get("slow_mo") else 1.0),
            "transition": s.get("transition") or None,
            "clip_duration_s": _clip_length(proj, s),
            "included": bool(s.get("included", True)),
            "thumb_url": f"/api/v1/video-studio/projects/{pid}/clips/{s['clip_id']}/thumb",
        }
        for s in raw_shots
    ]

    output = proj.get("output")
    public_output = None
    if output and Path(output.get("output_path", "")).exists():
        public_output = {
            "duration_s": output.get("duration_s", 0.0),
            "width": output.get("width", 1280),
            "height": output.get("height", 720),
            "shot_count": output.get("shot_count", 0),
            "size_bytes": output.get("size_bytes", 0),
            "preview_url": f"/api/v1/video-studio/projects/{pid}/preview?v={proj.get('updated_at', '')}",
            "download_url": f"/api/v1/video-studio/projects/{pid}/download",
        }

    return {
        "id": pid,
        "title": proj.get("title", ""),
        "event_type": proj.get("event_type", "wedding"),
        "event_date": proj.get("event_date", ""),
        "venue": proj.get("venue", ""),
        "theme_id": proj.get("theme_id", "royal_classic"),
        "film_mode": proj.get("film_mode", "highlight"),
        "aspect_ratio": proj.get("aspect_ratio", "16:9"),
        "music_id": proj.get("music_id", "royal-strings"),
        "custom_music_name": proj.get("custom_music_name"),
        "director": {**default_director(), **(proj.get("director") or {})},
        "album_id": proj.get("album_id"),
        "status": proj.get("status", "draft"),
        "progress": proj.get("progress", 0),
        "stage": proj.get("stage", ""),
        "queue_position": render_queue.status_for(pid)["queue_position"],
        "queue": render_queue.status_for(pid),
        "error": proj.get("error"),
        "clips": clips,
        "timeline": {
            "shots": shots,
            "dropped_count": (proj.get("timeline") or {}).get("dropped_count", 0),
            "chapters": (proj.get("timeline") or {}).get("chapters", []),
            "estimated_duration_s": (proj.get("timeline") or {}).get("estimated_duration_s", 0.0),
        },
        "output": public_output,
        "metrics": proj.get("metrics") or {},
        "raw_cleaned": bool(proj.get("raw_cleaned", False)),
        "created_at": proj.get("created_at"),
        "updated_at": proj.get("updated_at"),
    }



def _clip_length(proj: dict[str, Any], shot: dict[str, Any]) -> float:
    for c in proj.get("clips") or []:
        if c["id"] == shot.get("clip_id"):
            return float(c.get("duration_s") or 0.0)
    return 0.0

def _resolve_music_path(proj: dict[str, Any]) -> tuple[Path | None, int]:
    if proj.get("music_id") == "custom" and proj.get("custom_music_path"):
        p = Path(proj["custom_music_path"])
        if p.exists():
            return p, 92
    if proj.get("music_id") == "none":
        return None, 90
    tr = track_by_id(proj.get("music_id") or "royal-strings")
    if tr and Path(tr["file"]).exists():
        return Path(tr["file"]), int(tr.get("bpm", 90))
    return None, 90


def _stream_file_with_range(request: Request, file_path: Path, media_type: str, download_name: str | None = None):
    """Serve MP4/WAV with full HTTP Range support for smooth browser scrubbing."""
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Media file not found")

    file_size = file_path.stat().st_size
    headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cross-Origin-Resource-Policy": "cross-origin",
        "Cache-Control": "no-cache",
    }
    if download_name:
        headers["Content-Disposition"] = f'attachment; filename="{download_name}"'

    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path=file_path, media_type=media_type, headers=headers)

    m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not m:
        return FileResponse(path=file_path, media_type=media_type, headers=headers)

    start = int(m.group(1)) if m.group(1) else 0
    end = int(m.group(2)) if m.group(2) else file_size - 1
    end = min(end, file_size - 1)
    if start > end or start >= file_size:
        raise HTTPException(status_code=416, detail="Requested range not satisfiable")

    chunk_len = end - start + 1
    headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    headers["Content-Length"] = str(chunk_len)

    def _iter_range():
        with file_path.open("rb") as fh:
            fh.seek(start)
            remaining = chunk_len
            while remaining > 0:
                data = fh.read(min(262144, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(_iter_range(), status_code=206, media_type=media_type, headers=headers)


# ---------------------------------------------------------------------------
# Metadata & Project CRUD
# ---------------------------------------------------------------------------

@router.get("/meta")
async def get_studio_meta():
    return {
        "product": "Album Intelligence",
        "event_types": list(EVENT_PROFILES.values()),
        "themes": [
            {
                "id": t["id"],
                "label": t["label"],
                "tagline": t["tagline"],
                "swatch": t["swatch"],
                "transition": t["transition"],
                "light_leak": t["light_leak"],
            }
            for t in VISUAL_THEMES.values()
        ],
        "film_modes": [
            {
                "id": m["id"],
                "label": m["label"],
                "duration_label": m["duration_label"],
                "description": m["description"],
                "target_seconds": m["target_seconds"],
            }
            for m in FILM_MODES.values()
        ],
        "aspect_ratios": list(ASPECT_RATIOS.values()),
        "music_tracks": studio_tracks(),
    }


@router.get("/music/{track_id}/stream")
async def stream_studio_music(track_id: str, request: Request):
    tr = track_by_id(track_id)
    if not tr or not Path(tr["file"]).exists():
        raise HTTPException(status_code=404, detail="Music track not found")
    return _stream_file_with_range(request, Path(tr["file"]), "audio/wav")


@router.post("/projects")
async def api_create_project(body: CreateProjectIn):
    proj = create_project(body.model_dump())
    return _public_project(proj)


@router.get("/projects")
async def api_list_projects():
    return {"projects": [_public_project(p) for p in list_projects()]}


@router.get("/projects/{project_id}")
async def api_get_project(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")
    return _public_project(proj)


@router.delete("/projects/{project_id}")
async def api_delete_project(project_id: str):
    if not delete_project(project_id):
        raise HTTPException(status_code=404, detail="Video project not found")
    return {"deleted": True, "id": project_id}


# ---------------------------------------------------------------------------
# Footage Upload, Custom Music & Google Drive Import
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/upload")
async def api_upload_footage(project_id: str, files: list[UploadFile] = File(...)):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")

    pdir = project_dir(project_id)
    raw_dir = pdir / "raw"
    thumbs_dir = pdir / "thumbs"
    raw_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    added: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []

    for upload in files:
        orig_name = upload.filename or "clip.mp4"
        if is_image_name(orig_name):
            rejected.append(
                {
                    "name": orig_name,
                    "reason": "Still photos are not accepted in Video Studio. Upload genuine moving video clips (MP4, MOV, MKV, WebM).",
                }
            )
            await upload.close()
            continue
        if not is_allowed_video_name(orig_name):
            rejected.append(
                {
                    "name": orig_name,
                    "reason": "Unsupported file format. Please upload MP4, MOV, MKV, WebM, or M4V video files.",
                }
            )
            await upload.close()
            continue

        clip_id = f"clip_{uuid.uuid4().hex[:8]}"
        ext = Path(orig_name).suffix.lower() or ".mp4"
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(orig_name).stem)[:60] or clip_id
        dest = raw_dir / f"{clip_id}_{safe_stem}{ext}"

        try:
            with dest.open("wb") as out_fh:
                while True:
                    chunk = await upload.read(1024 * 512)
                    if not chunk:
                        break
                    out_fh.write(chunk)
        finally:
            await upload.close()

        try:
            meta = probe_video(dest)
            thumb = extract_thumbnail(dest, thumbs_dir / f"{clip_id}.jpg", duration_s=meta["duration_s"])
            clip_entry = {
                "id": clip_id,
                "name": orig_name,
                "path": str(dest),
                "thumb_path": str(thumb),
                "order": len(proj["clips"]) + len(added),
                "source": "upload",
                **meta,
            }
            added.append(clip_entry)
        except VideoIngestError as exc:
            dest.unlink(missing_ok=True)
            rejected.append({"name": orig_name, "reason": str(exc)})

    if not added and rejected:
        raise HTTPException(status_code=400, detail=rejected[0]["reason"])

    proj["clips"].extend(added)
    proj["raw_cleaned"] = False
    proj["error"] = None
    if proj["status"] == "error":
        proj["status"] = "draft"
    proj["stage"] = f"{len(proj['clips'])} raw clip(s) ready for auto-edit"
    save_project(proj)

    return {
        "project": _public_project(proj),
        "added_count": len(added),
        "rejected": rejected,
    }


@router.post("/projects/{project_id}/music")
async def api_upload_custom_music(project_id: str, file: UploadFile = File(...)):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")

    orig_name = file.filename or "soundtrack.mp3"
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        await file.close()
        raise HTTPException(status_code=400, detail="Unsupported audio format. Upload MP3, WAV, M4A, AAC, or OGG.")

    music_dir = project_dir(project_id) / "music"
    music_dir.mkdir(parents=True, exist_ok=True)
    dest = music_dir / f"custom_bgm{ext}"
    try:
        with dest.open("wb") as out_fh:
            while True:
                chunk = await file.read(1024 * 256)
                if not chunk:
                    break
                out_fh.write(chunk)
    finally:
        await file.close()

    proj["music_id"] = "custom"
    proj["custom_music_path"] = str(dest)
    proj["custom_music_name"] = orig_name
    save_project(proj)
    return _public_project(proj)


@router.delete("/projects/{project_id}/clips/{clip_id}")
async def api_remove_clip(project_id: str, clip_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")
    kept = []
    removed = None
    for c in proj.get("clips") or []:
        if c["id"] == clip_id:
            removed = c
        else:
            kept.append(c)
    if not removed:
        raise HTTPException(status_code=404, detail="Clip not found")
    Path(removed.get("path", "")).unlink(missing_ok=True)
    Path(removed.get("thumb_path", "")).unlink(missing_ok=True)
    proj["clips"] = kept
    save_project(proj)
    return _public_project(proj)


@router.get("/projects/{project_id}/clips/{clip_id}/thumb")
async def api_clip_thumb(project_id: str, clip_id: str):
    thumb = project_dir(project_id) / "thumbs" / f"{clip_id}.jpg"
    if not thumb.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    return FileResponse(
        path=thumb,
        media_type="image/jpeg",
        headers={"Cross-Origin-Resource-Policy": "cross-origin", "Cache-Control": "public, max-age=3600"},
    )


def _run_drive_import_job(project_id: str, url: str) -> None:
    try:
        pdir = project_dir(project_id)
        raw_dir = pdir / "raw"
        thumbs_dir = pdir / "thumbs"

        def _cb(idx: int, total: int, msg: str) -> None:
            pct = min(90, int((idx / max(1, total)) * 85))
            update_project(project_id, status="importing", progress=pct, stage=msg, error=None)

        files = import_from_drive(url, raw_dir, progress_cb=_cb)
        proj = load_project(project_id)
        if not proj:
            return

        added = 0
        for path in files:
            try:
                meta = probe_video(path)
                clip_id = f"clip_{uuid.uuid4().hex[:8]}"
                thumb = extract_thumbnail(path, thumbs_dir / f"{clip_id}.jpg", duration_s=meta["duration_s"])
                proj["clips"].append(
                    {
                        "id": clip_id,
                        "name": path.name,
                        "path": str(path),
                        "thumb_path": str(thumb),
                        "order": len(proj["clips"]),
                        "source": "google_drive",
                        **meta,
                    }
                )
                added += 1
            except VideoIngestError:
                path.unlink(missing_ok=True)

        if added == 0:
            raise DriveAccessError("Downloaded files were not valid video clips. Please verify the Drive folder contains MP4/MOV videos.")

        proj["status"] = "draft"
        proj["progress"] = 100
        proj["stage"] = f"Imported {added} clip(s) from Google Drive"
        proj["error"] = None
        proj["raw_cleaned"] = False
        save_project(proj)
    except Exception as exc:
        logger.warning("Drive import failed for %s: %s", project_id, exc)
        current = load_project(project_id) or {}
        # A failed import must not hide a film that is already rendered.
        keep_ready = bool(current.get("output"))
        update_project(
            project_id,
            status="ready" if keep_ready else "error",
            progress=100 if keep_ready else 0,
            stage="Film ready to preview & download" if keep_ready else "Google Drive import failed",
            error=str(exc),
        )


@router.post("/projects/{project_id}/import-drive")
async def api_import_drive(project_id: str, body: DriveImportIn):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")

    # Validate URL synchronously so invalid links get an instant 400 error
    try:
        parsed = parse_drive_url(body.url)
    except DriveAccessError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    update_project(
        project_id,
        status="importing",
        progress=5,
        stage=f"Connecting to Google Drive {parsed['kind']}…",
        error=None,
    )
    threading.Thread(target=_run_drive_import_job, args=(project_id, body.url), daemon=True).start()
    return _public_project(load_project(project_id) or proj)


# ---------------------------------------------------------------------------
# Smart Auto-Edit & Render Pipeline
# ---------------------------------------------------------------------------

def _run_generate_job(project_id: str, reuse_timeline: bool = False) -> None:
    t0 = time.monotonic()
    try:
        proj = load_project(project_id)
        if not proj:
            return
        clips = proj.get("clips") or []
        if not clips:
            raise ValueError("Upload raw video clips or import from Google Drive before generating.")

        music_path, bpm = _resolve_music_path(proj)
        analysis_s = float((proj.get("metrics") or {}).get("analysis_s", 0.0))

        if not reuse_timeline or not (proj.get("timeline") or {}).get("shots"):
            update_project(
                project_id,
                status="analyzing",
                progress=12,
                stage="Analyzing raw footage, dropping shaky/blurry frames & scoring faces…",
                error=None,
            )
            ta = time.monotonic()
            timeline = analyze_and_plan_timeline(
                clips=clips,
                event_type=proj.get("event_type", "wedding"),
                film_mode=proj.get("film_mode", "highlight"),
                bpm=bpm,
            )
            analysis_s = round(time.monotonic() - ta, 2)
            if not timeline["shots"]:
                raise ValueError("No usable moving video segments could be extracted from the uploaded clips.")
            proj = update_project(
                project_id,
                status="rendering",
                progress=32,
                stage=f"Selected {len(timeline['shots'])} hero moments (dropped {timeline['dropped_count']} junk segments)…",
                timeline=timeline,
            ) or proj
        else:
            proj = update_project(
                project_id,
                status="rendering",
                progress=35,
                stage="Updating film with your timeline edits…",
                error=None,
            ) or proj

        pdir = project_dir(project_id)
        work_dir = pdir / "work"
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = pdir / "output" / f"album_intelligence_{project_id}.mp4"

        tr = time.monotonic()

        def _render_cb(pct: int, stage: str) -> None:
            update_project(project_id, status="rendering", progress=pct, stage=stage)

        result = render_studio_film(
            project=proj,
            shots=(proj.get("timeline") or {}).get("shots") or [],
            music_path=music_path,
            work_dir=work_dir,
            out_mp4=out_mp4,
            progress_cb=_render_cb,
        )
        render_s = round(time.monotonic() - tr, 2)
        total_s = round(time.monotonic() - t0, 2)

        # Clean work intermediates immediately so disk stays lean
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        update_project(
            project_id,
            status="ready",
            progress=100,
            stage="Film ready to preview & download",
            error=None,
            output=result,
            metrics={
                "analysis_s": analysis_s,
                "render_s": render_s,
                "total_s": total_s,
            },
        )
    except Exception as exc:
        logger.exception("Video generation failed for %s", project_id)
        update_project(
            project_id,
            status="error",
            progress=0,
            stage="Generation failed",
            error=str(exc),
        )


def _enqueue_render(project_id: str, reuse_timeline: bool, active_stage: str) -> None:
    def _on_queued(pos: int) -> None:
        update_project(
            project_id,
            status="queued",
            progress=4,
            stage=f"Queued for render (position #{pos})…",
            error=None,
        )

    qinfo = render_queue.enqueue(
        project_id,
        lambda: _run_generate_job(project_id, reuse_timeline),
        on_queued=_on_queued,
    )
    if qinfo["queue_position"] == 0:
        update_project(
            project_id,
            status="rendering" if reuse_timeline else "analyzing",
            progress=15 if reuse_timeline else 5,
            stage=active_stage,
            error=None,
        )


@router.post("/projects/{project_id}/generate")
async def api_generate_film(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")
    if not proj.get("clips"):
        raise HTTPException(status_code=400, detail="Please upload raw video clips or import from Google Drive first.")
    if proj.get("status") in {"queued", "analyzing", "rendering", "importing"}:
        return _public_project(proj)

    _enqueue_render(project_id, reuse_timeline=False, active_stage="Starting Album Intelligence video engine…")
    return _public_project(load_project(project_id) or proj)


@router.patch("/projects/{project_id}/timeline")
async def api_update_timeline(project_id: str, body: TimelineUpdateIn):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Video project not found")

    for field in ("title", "event_type", "event_date", "venue", "theme_id", "film_mode", "aspect_ratio", "music_id"):
        val = getattr(body, field)
        if val is not None:
            proj[field] = val.strip() if isinstance(val, str) else val

    timeline = proj.get("timeline") or {"shots": [], "dropped_count": 0, "chapters": [], "estimated_duration_s": 0.0}
    shots: list[dict[str, Any]] = timeline.get("shots") or []

    if body.shots:
        updates_by_id = {u.shot_id: u for u in body.shots}
        for s in shots:
            u = updates_by_id.get(s["shot_id"])
            if not u:
                continue
            if u.slow_mo is not None:
                s["slow_mo"] = u.slow_mo
            if u.included is not None:
                s["included"] = u.included
            if u.chapter_label is not None:
                label = u.chapter_label.strip()
                if label:
                    s["chapter_label"] = label[:60]
            clip_len = _clip_length(proj, s)
            if u.start_s is not None or u.end_s is not None:
                start = float(u.start_s) if u.start_s is not None else float(s["start_s"])
                end = float(u.end_s) if u.end_s is not None else float(s["end_s"])
                if start < 0:
                    raise HTTPException(status_code=422, detail="Trim start cannot be negative.")
                if clip_len and end > clip_len + 0.05:
                    raise HTTPException(status_code=422, detail=f"Trim end cannot exceed the clip length ({clip_len:.2f}s).")
                if end - start < 0.5:
                    raise HTTPException(status_code=422, detail="A shot must be at least 0.5 seconds long.")
                s["start_s"] = round(start, 2)
                s["end_s"] = round(min(end, clip_len) if clip_len else end, 2)
                s["duration_s"] = round(s["end_s"] - s["start_s"], 2)
                if clip_len:
                    s["clip_duration_s"] = clip_len
            if u.speed is not None:
                speed = round(float(u.speed), 2)
                if speed not in SPEED_PRESETS:
                    raise HTTPException(status_code=422, detail="Speed must be 0.5x, 0.68x or 1.0x.")
                s["speed"] = speed
                s["slow_mo"] = speed < 1.0
            elif u.slow_mo is not None:
                s["speed"] = 0.68 if u.slow_mo else 1.0
            if u.transition is not None:
                tr = u.transition.strip().lower()
                if tr in {"", "auto", "theme"}:
                    s["transition"] = None
                elif tr in TRANSITION_STYLES:
                    s["transition"] = tr
                else:
                    raise HTTPException(status_code=422, detail="Transition must be dissolve, warm_light_leak, film_fade or clean_cut.")

    if body.shot_order:
        by_id = {s["shot_id"]: s for s in shots}
        reordered = [by_id[sid] for sid in body.shot_order if sid in by_id]
        leftovers = [s for s in shots if s["shot_id"] not in set(body.shot_order)]
        shots = reordered + leftovers

    if body.director is not None:
        director = {**default_director(), **(proj.get("director") or {})}
        d = body.director
        if d.letterbox is not None:
            director["letterbox"] = bool(d.letterbox)
        if d.grade_intensity is not None:
            gi = d.grade_intensity.strip().lower()
            if gi not in GRADE_INTENSITIES:
                raise HTTPException(status_code=422, detail="Colour grade intensity must be natural, cinematic or rich_film.")
            director["grade_intensity"] = gi
        if d.export_quality is not None:
            eq = d.export_quality.strip().lower()
            if eq not in EXPORT_QUALITIES:
                raise HTTPException(status_code=422, detail="Export quality must be 720p or 1080p.")
            director["export_quality"] = eq
        for key in ("music_volume", "original_audio_volume"):
            val = getattr(d, key)
            if val is not None:
                if not 0 <= float(val) <= 100:
                    raise HTTPException(status_code=422, detail="Volume must be between 0 and 100.")
                director[key] = round(float(val), 1)
        proj["director"] = director

    number_chapters_in_playback_order(shots)
    timeline["shots"] = shots
    proj["timeline"] = timeline
    save_project(proj)

    if body.rerender and proj.get("clips"):
        _enqueue_render(project_id, reuse_timeline=bool(shots), active_stage="Re-rendering with your updates…")

    return _public_project(load_project(project_id) or proj)


# ---------------------------------------------------------------------------
# Preview, Download & Ephemeral Cache Cleanup
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/preview")
async def api_preview_video(project_id: str, request: Request):
    proj = load_project(project_id)
    if not proj or not proj.get("output"):
        raise HTTPException(status_code=404, detail="Generated film not ready yet")
    out_path = Path(proj["output"]["output_path"])
    return _stream_file_with_range(request, out_path, "video/mp4")


@router.get("/projects/{project_id}/download")
async def api_download_video(project_id: str, request: Request):
    proj = load_project(project_id)
    if not proj or not proj.get("output"):
        raise HTTPException(status_code=404, detail="Generated film not ready yet")
    out_path = Path(proj["output"]["output_path"])
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", (proj.get("title") or "Album_Intelligence_Film")).strip("_") or "Album_Intelligence_Film"
    return _stream_file_with_range(request, out_path, "video/mp4", download_name=f"{safe_title}.mp4")


@router.delete("/projects/{project_id}/raw-cache")
async def api_clean_raw_cache(project_id: str):
    if not load_project(project_id):
        raise HTTPException(status_code=404, detail="Video project not found")
    return clean_raw_cache(project_id)


# ---------------------------------------------------------------------------
# Studio Storage Hygiene & Queue Telemetry
# ---------------------------------------------------------------------------

@router.get("/storage")
async def api_video_storage_summary(max_age_hours: float = 24.0):
    return {
        **get_storage_summary(max_age_hours=max_age_hours),
        "queue": render_queue.snapshot(),
    }


@router.post("/storage/cleanup")
async def api_video_storage_cleanup(body: StorageCleanupIn | None = None):
    cfg = body or StorageCleanupIn()
    return {
        **cleanup_studio_storage(
            max_age_hours=cfg.max_age_hours,
            include_raw_cache=cfg.include_raw_cache,
        ),
        "queue": render_queue.snapshot(),
    }
