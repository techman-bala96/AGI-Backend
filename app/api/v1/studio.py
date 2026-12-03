"""Chunked uploads, face detection, footage, songs, and film render."""
from __future__ import annotations

import math
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.session import get_db
from ...models.models import Album, FilmEdit, FilmRenderJob, FootageClip, MultipartUpload, SongTrack
from ...schemas.album import ImageEditUpdate, ImageResponse
from ...services.face_detect import detect_faces
from ...services.image_album_service import ImageAlbumService
from ...services.storage import storage_service
from ...services.studio_jobs import probe_media, render_film
from ..deps import get_image_album_service

router = APIRouter()

PART_SIZE = 5 * 1024 * 1024


class MultipartInit(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"
    size_bytes: int = Field(ge=0)
    kind: str  # photo | footage | song


class PartRef(BaseModel):
    part_number: int
    etag: str


class MultipartComplete(BaseModel):
    parts: list[PartRef]


class RegisterMedia(BaseModel):
    filename: str
    s3_key: str
    content_type: str | None = None


class DetectByKey(BaseModel):
    key: str


class TimelineBody(BaseModel):
    clips: list[dict[str, Any]] = []
    songs: list[dict[str, Any]] = []
    volumes: dict[str, Any] = {}
    markers: list[dict[str, Any]] = []
    brief: dict[str, Any] = {}
    music_id: str | None = None


def _media(row, kind: str) -> dict:
    return {
        "id": row.id,
        "album_id": row.album_id,
        "filename": row.filename,
        "content_type": row.content_type,
        "duration_sec": row.duration_sec,
        "width": getattr(row, "width", None),
        "height": getattr(row, "height", None),
        "playback_url": storage_service.playback_url(row.storage_path),
        "kind": kind,
    }


async def _album(db: AsyncSession, album_id: int) -> Album:
    album = await db.get(Album, album_id)
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    return album


@router.post("/albums/{album_id}/uploads/multipart")
async def init_multipart(album_id: int, body: MultipartInit, db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    if body.kind not in ("photo", "footage", "song"):
        raise HTTPException(status_code=400, detail="kind must be photo, footage, or song")
    part_count = max(1, math.ceil(body.size_bytes / PART_SIZE)) if body.size_bytes else 1
    upload_id = uuid.uuid4().hex
    key = storage_service.new_object_key(album_id, body.kind, body.filename)
    s3_id = None
    if storage_service.mode == "s3":
        s3_id = storage_service.create_s3_multipart(key, body.content_type)
    row = MultipartUpload(
        id=upload_id,
        album_id=album_id,
        object_key=key,
        content_type=body.content_type,
        kind=body.kind,
        part_size=PART_SIZE,
        size_bytes=body.size_bytes,
        part_count=part_count,
        status="OPEN",
        s3_upload_id=s3_id,
    )
    db.add(row)
    await db.commit()
    parts = []
    for n in range(1, part_count + 1):
        if s3_id:
            url = storage_service.presign_s3_part(key, s3_id, n)
        else:
            url = storage_service.part_put_url(upload_id, n)
        parts.append({"part_number": n, "upload_url": url})
    return {
        "upload_id": upload_id,
        "key": key,
        "part_size": PART_SIZE,
        "part_count": part_count,
        "parts": parts,
    }


@router.put("/uploads/parts/{upload_id}/{part_number}")
async def put_part(
    upload_id: str,
    part_number: int,
    request: Request,
    exp: int = Query(...),
    sig: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    key = f"multipart/{upload_id}/{part_number}"
    if not storage_service.verify(key, exp, sig):
        raise HTTPException(status_code=403, detail="Bad or expired upload signature")
    row = await db.get(MultipartUpload, upload_id)
    if not row or row.status != "OPEN":
        raise HTTPException(status_code=404, detail="Upload not found")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Empty part")
    etag = storage_service.write_part(upload_id, part_number, data)
    return Response(status_code=200, headers={"ETag": etag, "x-etag": etag})


@router.put("/uploads/direct")
async def put_direct(
    request: Request,
    key: str = Query(...),
    exp: int = Query(...),
    sig: str = Query(...),
):
    if not storage_service.verify(key, exp, sig):
        raise HTTPException(status_code=403, detail="Bad or expired upload signature")
    data = await request.body()
    storage_service.put_bytes(data, key, "application/octet-stream")
    return {"key": key, "size_bytes": len(data)}


@router.post("/albums/{album_id}/uploads/multipart/{upload_id}/complete")
async def complete_multipart(
    album_id: int,
    upload_id: str,
    body: MultipartComplete,
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(MultipartUpload, upload_id)
    if not row or row.album_id != album_id:
        raise HTTPException(status_code=404, detail="Upload not found")
    ordered = sorted(body.parts, key=lambda p: p.part_number)
    if row.s3_upload_id:
        storage_service.complete_s3_multipart(
            row.object_key,
            row.s3_upload_id,
            [{"PartNumber": p.part_number, "ETag": p.etag} for p in ordered],
        )
        size = row.size_bytes or 0
    else:
        size = storage_service.assemble_parts(upload_id, row.object_key, [p.part_number for p in ordered])
    row.status = "COMPLETED"
    await db.commit()
    return {"key": row.object_key, "size_bytes": size, "kind": row.kind}


@router.get("/media")
async def get_media(key: str = Query(...), exp: int = Query(...), sig: str = Query(...)):
    if not storage_service.verify(key, exp, sig):
        raise HTTPException(status_code=403, detail="Bad or expired media signature")
    path = storage_service._path(key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)


@router.post("/albums/{album_id}/faces/detect")
async def detect_upload(album_id: int, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    data = await file.read()
    faces = detect_faces(data)
    ext = (file.filename or "jpg").rsplit(".", 1)[-1]
    key = storage_service.key_raw_upload(album_id, uuid.uuid4().hex, ext)
    storage_service.put_bytes(data, key, file.content_type or "image/jpeg")
    return {"faces": faces, "key": key, "playback_url": storage_service.playback_url(key)}


@router.post("/albums/{album_id}/faces/detect-key")
async def detect_key(album_id: int, body: DetectByKey, db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    try:
        data = storage_service.get_bytes(body.key)
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Sample not in storage") from exc
    return {"faces": detect_faces(data), "key": body.key, "playback_url": storage_service.playback_url(body.key)}


@router.patch("/images/{album_id}/images/{image_id}", response_model=ImageResponse)
async def save_image_edit(
    album_id: int,
    image_id: int,
    body: ImageEditUpdate,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    return await svc.save_edit(album_id, image_id, body.edit_params)


async def _register_clip(db: AsyncSession, album_id: int, body: RegisterMedia, model, kind: str):
    await _album(db, album_id)
    if not storage_service.exists(body.s3_key):
        raise HTTPException(status_code=400, detail="Upload is not in storage yet")
    meta = probe_media(body.s3_key)
    kwargs = dict(
        album_id=album_id,
        filename=body.filename,
        storage_path=body.s3_key,
        content_type=body.content_type,
        duration_sec=meta.get("duration"),
    )
    if kind == "footage":
        kwargs["width"] = meta.get("width")
        kwargs["height"] = meta.get("height")
    row = model(**kwargs)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _media(row, kind)


@router.post("/albums/{album_id}/footage")
async def add_footage(album_id: int, body: RegisterMedia, db: AsyncSession = Depends(get_db)):
    return await _register_clip(db, album_id, body, FootageClip, "footage")


@router.get("/albums/{album_id}/footage")
async def list_footage(album_id: int, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(FootageClip).where(FootageClip.album_id == album_id).order_by(FootageClip.id))).scalars()
    return [_media(r, "footage") for r in rows]


@router.delete("/albums/{album_id}/footage/{clip_id}")
async def delete_footage(album_id: int, clip_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(FootageClip, clip_id)
    if not row or row.album_id != album_id:
        raise HTTPException(status_code=404, detail="Clip not found")
    await db.delete(row)
    await db.commit()
    return {"ok": True}


@router.post("/albums/{album_id}/songs")
async def add_song(album_id: int, body: RegisterMedia, db: AsyncSession = Depends(get_db)):
    return await _register_clip(db, album_id, body, SongTrack, "song")


@router.get("/albums/{album_id}/songs")
async def list_songs(album_id: int, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(SongTrack).where(SongTrack.album_id == album_id).order_by(SongTrack.id))).scalars()
    return [_media(r, "song") for r in rows]


@router.delete("/albums/{album_id}/songs/{song_id}")
async def delete_song(album_id: int, song_id: int, db: AsyncSession = Depends(get_db)):
    row = await db.get(SongTrack, song_id)
    if not row or row.album_id != album_id:
        raise HTTPException(status_code=404, detail="Song not found")
    await db.delete(row)
    await db.commit()
    return {"ok": True}


@router.get("/albums/{album_id}/film")
async def get_film(album_id: int, db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    row = (await db.execute(select(FilmEdit).where(FilmEdit.album_id == album_id))).scalar_one_or_none()
    base = {"clips": [], "songs": [], "volumes": {}, "markers": [], "brief": {}, "music_id": None}
    if row and row.timeline_json:
        base.update(row.timeline_json)
    return base


@router.put("/albums/{album_id}/film")
async def put_film(album_id: int, body: TimelineBody, db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    row = (await db.execute(select(FilmEdit).where(FilmEdit.album_id == album_id))).scalar_one_or_none()
    payload = body.model_dump()
    if row:
        row.timeline_json = payload
    else:
        row = FilmEdit(album_id=album_id, timeline_json=payload)
        db.add(row)
    await db.commit()
    return payload


@router.get("/music")
async def list_music(event: str = ""):
    from ...services.music_library import tracks

    rows = tracks(event or None)
    return [
        {"id": row["id"], "title": row["title"], "events": row["events"], "license": row["license"], "source": row["source"]}
        for row in rows
    ]


@router.post("/albums/{album_id}/film/auto")
async def auto_film(album_id: int, db: AsyncSession = Depends(get_db)):
    """Cut dark, blank, blurry, shaky and idle parts, then lay the event's music bed."""
    from pathlib import Path

    from ...models.models import EventType
    from ...services.film_edit import keep_ranges, sample_clip
    from ...services.music_library import track_for

    album = await _album(db, album_id)
    event = await db.get(EventType, album.event_type_id) if album.event_type_id else None
    slug = (event.slug if event and event.slug else "wedding").replace("_", "-")
    footage = list(
        (await db.execute(select(FootageClip).where(FootageClip.album_id == album_id).order_by(FootageClip.id))).scalars()
    )
    if not footage:
        raise HTTPException(status_code=400, detail="Upload footage before auto-edit.")
    work = Path("/tmp") / f"agi-auto-{album_id}"
    work.mkdir(parents=True, exist_ok=True)
    clips: list[dict] = []
    order = 0
    notes: list[str] = []
    for row in footage:
        if not storage_service.exists(row.storage_path):
            continue
        samples = sample_clip(storage_service._path(row.storage_path), work / str(row.id))
        duration = float(row.duration_sec or (samples[-1]["t"] + 0.4 if samples else 0))
        kept = keep_ranges(samples, duration)
        dropped = [s["bad"][0] for s in samples if s["bad"]]
        if dropped:
            notes.append(f"{row.filename}: cut {', '.join(sorted(set(dropped)))}")
        for start, end in kept:
            clips.append({"footage_id": row.id, "in_sec": start, "out_sec": round(end, 2), "order": order})
            order += 1
    row = (await db.execute(select(FilmEdit).where(FilmEdit.album_id == album_id))).scalar_one_or_none()
    current = dict(row.timeline_json or {}) if row else {}
    music = current.get("music_id") or (track_for(slug) or {}).get("id")
    payload = {
        "clips": clips,
        "songs": current.get("songs") or [],
        "volumes": current.get("volumes") or {"song": -10, "live": -14, "ducking": "auto"},
        "markers": current.get("markers") or [],
        "brief": {**(current.get("brief") or {}), "event_slug": slug},
        "music_id": music,
        "auto_notes": notes,
    }
    if row:
        row.timeline_json = payload
    else:
        row = FilmEdit(album_id=album_id, timeline_json=payload)
        db.add(row)
    await db.commit()
    return payload


@router.post("/albums/{album_id}/film/render")
async def start_film_render(album_id: int, db: AsyncSession = Depends(get_db)):
    await _album(db, album_id)
    job = FilmRenderJob(album_id=album_id, status="QUEUED", progress=0)
    db.add(job)
    await db.commit()
    await db.refresh(job)
    import asyncio
    asyncio.create_task(render_film(album_id, job.id))
    return {"job_id": job.id, "status": job.status}


@router.get("/albums/{album_id}/film/jobs")
async def list_film_jobs(album_id: int, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(FilmRenderJob).where(FilmRenderJob.album_id == album_id).order_by(FilmRenderJob.id.desc()))
    ).scalars()
    out = []
    for job in rows:
        out.append(
            {
                "id": job.id,
                "status": job.status,
                "progress": job.progress,
                "error_message": job.error_message,
                "output_url": storage_service.playback_url(job.output_path) if job.output_path else None,
            }
        )
    return out
