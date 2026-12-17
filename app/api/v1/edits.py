"""Review editor history and chunked original uploads."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.session import get_db
from ..album_access import owned_album
from ..deps import CurrentUser

from ...services.derivatives import CHUNK_SIZE, ChunkedUpload, DerivativeCache, content_hash
from ...services.edit_history import load_edits, save_edits

router = APIRouter()
UPLOADS = ChunkedUpload(Path(__file__).resolve().parents[3] / "storage" / "chunk-uploads")
CACHE = DerivativeCache(Path(__file__).resolve().parents[3] / "storage" / "derivative-cache")


class EditDocument(BaseModel):
    ops: list[dict]


class UploadStart(BaseModel):
    filename: str
    size: int
    sha256: str


@router.get("/{album_id}/edits")
async def get_edits(album_id: int, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    return load_edits(album_id)


@router.put("/{album_id}/edits")
async def put_edits(album_id: int, body: EditDocument, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    return save_edits(album_id, body.ops)


@router.post("/{album_id}/uploads")
async def start_upload(album_id: int, body: UploadStart, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    cached = CACHE.get(body.sha256)
    if cached is not None:
        return {"already_processed": True, "sha256": body.sha256, "proxy_bytes": len(cached)}
    upload_id = uuid.uuid4().hex
    started = UPLOADS.start(upload_id, body.size, body.sha256)
    started["album_id"] = album_id
    started["already_processed"] = False
    started["chunk_size"] = CHUNK_SIZE
    return started


@router.put("/{album_id}/uploads/{upload_id}")
async def upload_chunk(album_id: int, upload_id: str, request: Request, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    index = int(request.headers.get("x-chunk-index") or 0)
    UPLOADS.write_chunk(upload_id, index, await request.body())
    return {"album_id": album_id, "upload_id": upload_id, "index": index}


@router.post("/{album_id}/uploads/{upload_id}/complete")
async def complete_upload(album_id: int, upload_id: str, user: CurrentUser, db: AsyncSession = Depends(get_db)) -> dict:
    await owned_album(db, album_id, user)
    try:
        data = UPLOADS.complete(upload_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    digest, proxy, cached = CACHE.proxy_for(data)
    return {
        "album_id": album_id,
        "sha256": digest,
        "proxy_bytes": len(proxy),
        "cached": cached,
        "full_bytes": len(data),
    }
