"""Local multipart uploads for the studio photo, footage, and song forms.

The browser PUTs each part to an absolute URL on this API, then asks to
complete the upload. Parts stay on disk. The finished object is the key the
image register reads back.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from sqlalchemy.ext.asyncio import AsyncSession

from ...db.session import get_db
from ...services.storage import storage_service
from ..album_access import owned_album
from ..deps import CurrentUser

router = APIRouter()

PART_SIZE = 5 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[3] / "storage" / "multipart-work"


class MultipartInit(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"
    size_bytes: int = Field(ge=0)
    kind: str


class PartRef(BaseModel):
    part_number: int
    etag: str


class MultipartComplete(BaseModel):
    parts: list[PartRef]


def _public_base() -> str:
    return os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:8001").rstrip("/")


def _meta_path(upload_id: str) -> Path:
    return ROOT / upload_id / "meta.json"


def _read_meta(upload_id: str) -> dict:
    path = _meta_path(upload_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Upload not found")
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/albums/{album_id}/uploads/multipart")
async def init_multipart(album_id: int, body: MultipartInit, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    if body.kind not in ("photo", "footage", "song"):
        raise HTTPException(status_code=400, detail="kind must be photo, footage, or song")
    part_count = max(1, -(-body.size_bytes // PART_SIZE)) if body.size_bytes else 1
    upload_id = uuid.uuid4().hex
    ext = body.filename.rsplit(".", 1)[-1] if "." in body.filename else "bin"
    key = storage_service.key_raw_upload(album_id, upload_id, ext)
    folder = ROOT / upload_id
    folder.mkdir(parents=True, exist_ok=True)
    meta = {
        "album_id": album_id,
        "key": key,
        "kind": body.kind,
        "filename": body.filename,
        "content_type": body.content_type,
        "part_count": part_count,
        "status": "OPEN",
        "user_id": user.id,
    }
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    base = _public_base()
    parts = [
        {
            "part_number": number,
            "upload_url": f"{base}/api/v1/uploads/parts/{upload_id}/{number}",
        }
        for number in range(1, part_count + 1)
    ]
    return {
        "upload_id": upload_id,
        "key": key,
        "part_size": PART_SIZE,
        "part_count": part_count,
        "parts": parts,
    }


@router.put("/uploads/parts/{upload_id}/{part_number}")
async def put_part(upload_id: str, part_number: int, request: Request, user: CurrentUser) -> Response:
    meta = _read_meta(upload_id)
    if meta.get("user_id") not in (None, user.id) and str(getattr(user, "role", "")).upper() not in {"ADMIN", "OWNER"}:
        raise HTTPException(status_code=404, detail="Upload not found")
    if meta.get("status") != "OPEN":
        raise HTTPException(status_code=404, detail="Upload not found")
    if part_number < 1 or part_number > int(meta["part_count"]):
        raise HTTPException(status_code=400, detail="Part number is outside this upload")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="Empty part")
    part = ROOT / upload_id / f"{part_number:05d}.part"
    part.write_bytes(data)
    etag = f"part-{part_number}"
    return Response(status_code=200, headers={"ETag": etag, "x-etag": etag})


@router.post("/albums/{album_id}/uploads/multipart/{upload_id}/complete")
async def complete_multipart(album_id: int, upload_id: str, body: MultipartComplete, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    meta = _read_meta(upload_id)
    if int(meta.get("album_id") or 0) != album_id:
        raise HTTPException(status_code=404, detail="Upload not found")
    ordered = sorted(body.parts, key=lambda part: part.part_number)
    chunks = []
    for part in ordered:
        path = ROOT / upload_id / f"{part.part_number:05d}.part"
        if not path.is_file():
            raise HTTPException(status_code=400, detail=f"Part {part.part_number} never arrived")
        chunks.append(path.read_bytes())
    data = b"".join(chunks)
    key = str(meta["key"])
    storage_service.save_local(data, key)
    meta["status"] = "COMPLETED"
    _meta_path(upload_id).write_text(json.dumps(meta), encoding="utf-8")
    return {"key": key, "size_bytes": len(data), "kind": meta.get("kind") or "photo"}


@router.post("/albums/{album_id}/faces/detect")
async def detect_upload(album_id: int, user: CurrentUser, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> dict:
    """Find faces in one registration photo (individual or group).

    Boxes are fractions of the photo size. Each face also carries a padded JPEG
    crop (base64 data URL) so the registry can show it and save it as that
    person's face sample. Detection runs in a worker thread.
    """
    await owned_album(db, album_id, user)
    from starlette.concurrency import run_in_threadpool

    from ...services.face_detect import decode_photo, registration_faces

    data = await file.read()
    if len(data) > 40 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="This photo is too large. Use a photo under 40 MB.")
    image = await run_in_threadpool(decode_photo, data)
    if image is None:
        raise HTTPException(status_code=400, detail="This file is not a photo the studio can read. Use a JPG or PNG.")
    height, width = image.shape[:2]
    crops = await run_in_threadpool(registration_faces, image)
    faces = []
    for face in crops:
        box = face["bbox"]
        faces.append(
            {
                "id": face["id"],
                "index": face["index"],
                "x": box["x"],
                "y": box["y"],
                "width": box["width"],
                "height": box["height"],
                "bbox": box,
                "crop": face["crop"],
            }
        )
    ext = (file.filename or "photo.jpg").rsplit(".", 1)[-1].lower() or "jpg"
    key = storage_service.key_raw_upload(album_id, uuid.uuid4().hex, ext)
    storage_service.save_local(data, key)
    return {"faces": faces, "count": len(faces), "width": width, "height": height, "key": key}


@router.put("/local-objects/{object_key:path}")
async def put_local_object(object_key: str, request: Request) -> Response:
    """Local stand-in for a presigned object PUT when no object store runs."""
    if ".." in object_key:
        raise HTTPException(status_code=400, detail="Bad key")
    storage_service.save_local(await request.body(), object_key)
    return Response(status_code=200)
