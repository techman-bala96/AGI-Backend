"""Auto-fill for albums built on the real PSD sheets (sheets whose layout has the PSD design).

Uses :mod:`app.services.real_fill`: people are detected once per photo and cached on the
image, every photo area gets an edge-to-edge cover crop that keeps faces, heads and
bodies whole, and photos are matched to areas by shape and content. An area with no
photo that fits stays empty and flagged for a manual pick; it is never letterboxed.
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .real_fill import Photo, assign, crop_region, detect, frames_for, is_real_psd_sheet, DETAIL_VERSION
from .storage import storage_service

log = logging.getLogger(__name__)

CACHE_KEY = "subjects_v1"


def _detail_bytes(data: bytes) -> dict | None:
    import cv2
    import numpy as np

    from .real_fill import detail_profile

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return detail_profile(img) if img is not None else None


def _detect_bytes(data: bytes) -> dict | None:
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)  # honours EXIF orientation
    if img is None:
        return None
    found = detect(img)
    found["width"], found["height"] = int(img.shape[1]), int(img.shape[0])
    return found


async def _subjects(img) -> dict | None:
    meta = dict(img.technical_metadata or {})
    cached = meta.get(CACHE_KEY)
    if isinstance(cached, dict) and cached.get("width") and (cached.get("detail") or {}).get("v") == DETAIL_VERSION:
        return cached
    if not img.storage_path or not storage_service.exists(img.storage_path):
        return cached if isinstance(cached, dict) and cached.get("width") else None
    try:
        data = await asyncio.to_thread(storage_service.get_bytes, img.storage_path)
        if isinstance(cached, dict) and cached.get("width"):
            # Older cache without the strip detail profile: add only that (fast, no re-detection).
            found = dict(cached)
            prof = await asyncio.to_thread(_detail_bytes, data)
            if prof:
                found["detail"] = prof
        else:
            found = await asyncio.to_thread(_detect_bytes, data)
    except Exception:  # unreadable file: leave it out of the fill
        log.exception("subject detection failed for image %s", img.id)
        return None
    if found is None:
        return None
    meta[CACHE_KEY] = found
    img.technical_metadata = meta
    return found


async def fill_real_psd(db, album_id: int) -> bool:
    """Fill a real-PSD album. Returns False when the album does not use real PSD sheets."""
    from ..models.models import Image, Sheet

    sheets = (
        await db.execute(
            select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order).options(selectinload(Sheet.slots))
        )
    ).scalars().all()
    if not sheets or not any(is_real_psd_sheet(sh.layout_json) for sh in sheets):
        return False
    images = (
        await db.execute(select(Image).where(Image.album_id == album_id).order_by(Image.id))
    ).scalars().all()
    photos: list[Photo] = []
    for img in images:
        if (img.cull_status or "") in {"culled", "rejected"}:
            continue
        found = await _subjects(img)
        if not found:
            continue
        quality = float(img.quality_score or 0)
        photos.append(
            Photo(
                id=str(img.id),
                name=img.filename or str(img.id),
                width=found["width"],
                height=found["height"],
                faces=[tuple(f) for f in found.get("faces") or []],
                people=[tuple(p) for p in found.get("people") or []],
                quality=min(1.0, quality / 100.0 if quality > 1 else quality),
                detail=found.get("detail"),
            )
        )
    used: set[str] = set()
    for sheet in sheets:
        layout = sheet.layout_json or {}
        canvas = layout.get("canvas") or {}
        slots = {str(s.id): s for s in sheet.slots}
        frames = frames_for(sheet.slots, float(canvas.get("width") or 8400), float(canvas.get("height") or 4500))
        placed = assign(frames, photos, used)  # fresh photos first across the album
        missing = [f for f in frames if f.id not in placed]
        if missing:
            on_sheet = {p.id for p, _ in placed.values()}
            placed.update(assign(missing, photos, on_sheet))  # never twice on one sheet
        for frame in frames:
            slot = slots[frame.id]
            if frame.id in placed:
                photo, fit = placed[frame.id]
                used.add(photo.id)
                slot.image_id = int(photo.id)
                slot.score = round(max(0.0, min(1.0, fit.score / 60.0)), 3)
                slot.status = "AUTO_FILLED"
                slot.crop_data = {
                    "crop_region": crop_region(photo, fit.crop),
                    "scale": 1.0,
                    "offset_x": 0.0,
                    "offset_y": 0.0,
                    "rotation": 0.0,
                    "fit": "cover",
                    "full_body": fit.full_body,
                }
            else:
                slot.image_id = None
                slot.score = None
                slot.status = "FLAGGED"
                slot.crop_data = None
    await db.flush()
    return True
