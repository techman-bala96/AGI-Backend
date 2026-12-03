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
from PIL import Image, ImageDraw, ImageFont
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
        "The whole clip stays. Dark, blurry and idle cuts need the studio worker, which is not running in this process."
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


def _title_card(brief: dict, dest: Path) -> None:
    image = Image.new("RGB", (1280, 720), (20, 17, 15))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    lines = [
        str(brief.get("event_name") or "The wedding of"),
        str(brief.get("main_persons") or ""),
        " · ".join(part for part in [str(brief.get("venue") or ""), str(brief.get("date") or "")] if part),
    ]
    y = 280
    for line in lines:
        if not line:
            continue
        draw.text((80, y), line[:80], fill=(243, 238, 230), font=font)
        y += 36
    image.save(dest, "JPEG", quality=90)


def _render(album_id: int, job_id: int) -> None:
    state = _load(album_id)
    jobs = state.get("jobs") or []
    job = next((item for item in jobs if item["id"] == job_id), None)
    if job is None:
        return
    job["status"] = "RUNNING"
    _save(album_id, state)
    try:
        footage = {row["id"]: row for row in state.get("footage") or []}
        clip = next((footage.get(item.get("footage_id")) for item in state.get("clips") or []), None)
        if clip is None and footage:
            clip = next(iter(footage.values()))
        if clip is None:
            raise RuntimeError("Upload footage before rendering.")
        source = storage_service.local_path(clip["storage_path"])
        if source is None:
            raise RuntimeError("The footage file is not on disk.")
        work = ROOT / str(album_id)
        work.mkdir(parents=True, exist_ok=True)
        title = work / f"{job_id}-title.jpg"
        output = work / f"{job_id}.mp4"
        _title_card(state.get("brief") or {}, title)
        music = _bed_path(state.get("music_id"))
        duration = min(float(clip.get("duration_sec") or 8), 12)
        command = [
            "ffmpeg", "-y",
            "-loop", "1", "-t", "2.5", "-i", str(title),
            "-t", str(duration), "-i", str(source),
        ]
        if music:
            command += ["-i", str(music)]
        filter_graph = (
            "[0:v]scale=1280:720,setsar=1,fps=30,format=yuv420p[t];"
            "[1:v]scale=1280:720,setsar=1,fps=30,format=yuv420p,fade=t=in:st=0:d=0.4[c];"
            "[t][c]concat=n=2:v=1:a=0[v]"
        )
        if music:
            filter_graph += f";[2:a]atrim=0:{duration + 2.5},afade=t=out:st={duration + 1.5}:d=1,volume=0.5[a]"
            command += ["-filter_complex", filter_graph, "-map", "[v]", "-map", "[a]", "-shortest"]
        else:
            command += ["-filter_complex", filter_graph, "-map", "[v]"]
        command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(output)]
        done = subprocess.run(command, capture_output=True, text=True, timeout=180)
        if done.returncode != 0 or not output.is_file():
            tail = (done.stderr or "").strip().splitlines()
            raise RuntimeError(tail[-1] if tail else "ffmpeg did not write a film")
        job["status"] = "COMPLETED"
        job["progress"] = 1
        job["output_url"] = f"{_public_base()}/api/v1/film-files/{album_id}/{job_id}.mp4"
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
