"""Film form for this API process.

The studio branch keeps footage in its own tables. This process stores the
timeline, clips and render jobs as files so the event-video screen can upload
a clip, pick a music bed, and render a short film with a title.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ...services.storage import storage_service

router = APIRouter()

ROOT = Path(__file__).resolve().parents[3] / "storage" / "film"
MUSIC = Path("/agent/repos/AGI-Backend/app/static/music")
BEDS = [
    {
        "id": "wedding-bed",
        "title": "Mandap evening",
        "events": ["wedding", "reception", "engagement"],
        "license": "Original composition. Royalty-free. Written for Album Generation Intelligence.",
        "source": "In-app music bed. Not a published song and not footage of this couple.",
        "file": "wedding.wav",
    },
    {
        "id": "birthday-bed",
        "title": "Afternoon lamp",
        "events": ["birthday", "anniversary", "retirement", "corporate"],
        "license": "Original composition. Royalty-free. Written for Album Generation Intelligence.",
        "source": "In-app music bed.",
        "file": "birthday.wav",
    },
    {
        "id": "family-bed",
        "title": "Courtyard",
        "events": ["baby-shower", "valaikappu", "maternity", "annaprasanam", "housewarming", "upanayanam"],
        "license": "Original composition. Royalty-free. Written for Album Generation Intelligence.",
        "source": "In-app music bed.",
        "file": "family.wav",
    },
]


class RegisterMedia(BaseModel):
    filename: str
    s3_key: str
    content_type: str | None = None


class TimelineBody(BaseModel):
    clips: list[dict] = []
    songs: list[dict] = []
    volumes: dict = {}
    markers: list[dict] = []
    brief: dict = {}
    music_id: str | None = None
    auto_notes: list[str] = []


def _public_base() -> str:
    return os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8001").rstrip("/")


def _path(album_id: int) -> Path:
    return ROOT / f"{album_id}.json"


def _load(album_id: int) -> dict:
    path = _path(album_id)
    if not path.is_file():
        return {
            "clips": [],
            "songs": [],
            "footage": [],
            "song_files": [],
            "volumes": {"song": -10, "live": -14, "ducking": "auto"},
            "markers": [],
            "brief": {},
            "music_id": None,
            "auto_notes": [],
            "jobs": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _save(album_id: int, state: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    _path(album_id).write_text(json.dumps(state), encoding="utf-8")


def _timeline(state: dict) -> dict:
    return {
        "clips": state.get("clips") or [],
        "songs": state.get("songs") or [],
        "volumes": state.get("volumes") or {},
        "markers": state.get("markers") or [],
        "brief": state.get("brief") or {},
        "music_id": state.get("music_id"),
        "auto_notes": state.get("auto_notes") or [],
    }


def _media(row: dict, kind: str) -> dict:
    key = row.get("storage_path") or ""
    return {
        "id": row["id"],
        "album_id": row.get("album_id"),
        "filename": row.get("filename"),
        "content_type": row.get("content_type"),
        "duration_sec": row.get("duration_sec"),
        "width": row.get("width"),
        "height": row.get("height"),
        "playback_url": f"{_public_base()}/api/v1/film-media?key={quote(key)}" if key else None,
        "kind": kind,
    }


def _duration(path: Path) -> float | None:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return float(out) if out else None
    except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
        return None


@router.get("/albums/{album_id}/footage")
async def list_footage(album_id: int) -> list:
    return [_media(row, "footage") for row in _load(album_id).get("footage") or []]


@router.post("/albums/{album_id}/footage")
async def add_footage(album_id: int, body: RegisterMedia) -> dict:
    path = storage_service.local_path(body.s3_key)
    if path is None:
        raise HTTPException(status_code=400, detail="Upload is not in storage yet")
    state = _load(album_id)
    row = {
        "id": len(state.get("footage") or []) + 1,
        "album_id": album_id,
        "filename": body.filename,
        "storage_path": body.s3_key,
        "content_type": body.content_type,
        "duration_sec": _duration(path),
    }
    state.setdefault("footage", []).append(row)
    _save(album_id, state)
    return _media(row, "footage")


@router.get("/albums/{album_id}/songs")
async def list_songs(album_id: int) -> list:
    return [_media(row, "song") for row in _load(album_id).get("song_files") or []]


@router.post("/albums/{album_id}/songs")
async def add_song(album_id: int, body: RegisterMedia) -> dict:
    path = storage_service.local_path(body.s3_key)
    if path is None:
        raise HTTPException(status_code=400, detail="Upload is not in storage yet")
    state = _load(album_id)
    row = {
        "id": len(state.get("song_files") or []) + 1,
        "album_id": album_id,
        "filename": body.filename,
        "storage_path": body.s3_key,
        "content_type": body.content_type,
        "duration_sec": _duration(path),
    }
    state.setdefault("song_files", []).append(row)
    _save(album_id, state)
    return _media(row, "song")


@router.get("/albums/{album_id}/film")
async def get_film(album_id: int) -> dict:
    return _timeline(_load(album_id))


@router.put("/albums/{album_id}/film")
async def put_film(album_id: int, body: TimelineBody) -> dict:
    state = _load(album_id)
    payload = body.model_dump()
    for key in ("clips", "songs", "volumes", "markers", "brief", "music_id", "auto_notes"):
        state[key] = payload.get(key)
    _save(album_id, state)
    return _timeline(state)


@router.get("/music")
async def list_music(event: str = "") -> list:
    slug = event.replace("_", "-")
    rows = BEDS
    if slug:
        matched = [row for row in BEDS if slug in row["events"]]
        if matched:
            rows = matched
    return [
        {"id": row["id"], "title": row["title"], "events": row["events"], "license": row["license"], "source": row["source"]}
        for row in rows
    ]


@router.get("/music/file/{name}")
async def music_file(name: str):
    if name not in {row["file"] for row in BEDS}:
        raise HTTPException(status_code=404, detail="That music bed is not in the studio")
    path = MUSIC / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The music bed file is not on this machine")
    return FileResponse(path)


@router.post("/albums/{album_id}/film/auto")
async def auto_film(album_id: int) -> dict:
    state = _load(album_id)
    footage = state.get("footage") or []
    if not footage:
        raise HTTPException(status_code=400, detail="Upload footage before auto-edit.")
    clips = []
    for index, row in enumerate(footage):
        duration = float(row.get("duration_sec") or 8)
        clips.append({"footage_id": row["id"], "in_sec": 0, "out_sec": round(min(duration, 12), 2), "order": index})
    music = state.get("music_id") or BEDS[0]["id"]
    state["clips"] = clips
    state["music_id"] = music
    state["auto_notes"] = [
        "Render reads every clip, drops dark, blurry, shaky and idle stretches, keeps the best moments in filming order, "
        "and cuts them on the beat of the music with a designed title and thank-you card."
    ]
    _save(album_id, state)
    return _timeline(state)


def _bed_path(music_id: str | None) -> Path | None:
    for row in BEDS:
        if row["id"] == music_id:
            path = MUSIC / row["file"]
            return path if path.is_file() else None
    path = MUSIC / BEDS[0]["file"]
    return path if path.is_file() else None


def _event_of(brief: dict) -> str:
    from ...services.film.titles import EVENT_WORDS

    raw = str(brief.get("event_type") or brief.get("event") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw in EVENT_WORDS:
        return raw
    name = str(brief.get("event_name") or "").lower()
    for key, word in EVENT_WORDS.items():
        if word.lower() in name or key.replace("_", " ") in name:
            return key
    return raw or "birthday"


def _render(album_id: int, job_id: int) -> None:
    from ...services.event_video import render_event_films

    state = _load(album_id)
    jobs = state.get("jobs") or []
    job = next((item for item in jobs if item["id"] == job_id), None)
    if job is None:
        return
    job["status"] = "RUNNING"
    _save(album_id, state)

    def save_progress(fraction: float, message: str) -> None:
        job["progress"] = fraction
        job["message"] = message
        fresh = _load(album_id)
        fresh["jobs"] = [job if item["id"] == job_id else item for item in fresh.get("jobs") or []]
        _save(album_id, fresh)

    try:
        footage = {row["id"]: row for row in state.get("footage") or []}
        ordered = [footage.get(item.get("footage_id")) for item in sorted(state.get("clips") or [], key=lambda c: c.get("order", 0))]
        rows = [row for row in ordered if row] or list(footage.values())
        seen, paths = set(), []
        for row in rows:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            path = storage_service.local_path(row["storage_path"])
            if path is None:
                raise RuntimeError(f"The footage file {row.get('filename')} is not on disk.")
            paths.append(path)
        if not paths:
            raise RuntimeError("Upload footage before rendering.")
        brief = state.get("brief") or {}
        event_name = str(brief.get("event_name") or "").strip()
        work = ROOT / str(album_id)
        work.mkdir(parents=True, exist_ok=True)
        report = render_event_films(
            paths,
            work,
            event=_event_of(brief),
            honoree=str(brief.get("honoree") or ""),
            title=event_name if len(event_name.split()) >= 2 else "",
            people=str(brief.get("main_persons") or ""),
            venue=str(brief.get("venue") or ""),
            date=str(brief.get("date") or ""),
            stem=str(job_id),
            progress=save_progress,
        )
        (work / f"{job_id}-16x9.mp4").replace(work / f"{job_id}.mp4")
        job["status"] = "COMPLETED"
        job["progress"] = 1
        job["output_url"] = f"{_public_base()}/api/v1/film-files/{album_id}/{job_id}.mp4"
        job["output_url_vertical"] = f"{_public_base()}/api/v1/film-files/{album_id}/{job_id}-9x16.mp4"
        job["kept"] = report["kept"]
        job["removed_reasons"] = report["removed_reasons"]
    except Exception as exc:
        job["status"] = "FAILED"
        job["error_message"] = str(exc)[:240]
    state = _load(album_id)
    fresh = state.get("jobs") or []
    for index, item in enumerate(fresh):
        if item["id"] == job_id:
            fresh[index] = job
    state["jobs"] = fresh
    _save(album_id, state)


@router.post("/albums/{album_id}/film/render")
async def render_film(album_id: int) -> dict:
    import threading

    state = _load(album_id)
    jobs = state.setdefault("jobs", [])
    job_id = len(jobs) + 1
    job = {"id": job_id, "status": "QUEUED", "progress": 0, "output_url": None, "error_message": None}
    jobs.append(job)
    _save(album_id, state)
    threading.Thread(target=_render, args=(album_id, job_id), daemon=True).start()
    return {"job_id": job_id, "status": "QUEUED"}


@router.get("/albums/{album_id}/film/jobs")
async def list_jobs(album_id: int) -> list:
    return _load(album_id).get("jobs") or []


@router.get("/film-media")
async def film_media(key: str):
    path = storage_service.local_path(key)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)


@router.get("/film-files/{album_id}/{name}")
async def film_file(album_id: int, name: str):
    path = ROOT / str(album_id) / name
    if not path.is_file() or path.suffix != ".mp4":
        raise HTTPException(status_code=404, detail="Film not found")
    return FileResponse(path, media_type="video/mp4")
