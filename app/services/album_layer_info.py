"""Per-album edit of a slot's placing / rule / edit.

The template value (PSD layer name, or the admin's edit) is copied into each album
slot's instructions when the album is built. A user's edit is stored on that album
slot only, so other albums made from the same template keep the template value.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import Album, Sheet, Slot, User
from .slot_layer_info import build_info, parse_layer_info


def _can_edit(user: User, album: Album) -> bool:
    role = str(getattr(user, "role", "") or "").upper()
    return role in {"ADMIN", "OWNER"} or album.user_id is None or album.user_id == user.id


def view_for(slot: Slot) -> dict:
    instructions = dict(slot.instructions or {})
    template = instructions.get("layer_info") or parse_layer_info(None)
    override = instructions.get("layer_info_override")
    effective = override or template
    source = "album" if override else ("template" if template.get("has_info") else "none")
    return {
        "slot_id": slot.id,
        "slot_name": slot.slot_id_in_layout,
        "template": template,
        "album_override": override,
        "effective": effective,
        "source": source,
    }


async def _load(db: AsyncSession, user: User, album_id: int, slot_id: int) -> tuple[Album, Slot]:
    album = await db.get(Album, album_id)
    if album is None:
        raise HTTPException(status_code=404, detail="Album not found")
    if not _can_edit(user, album):
        raise HTTPException(status_code=403, detail="Only the album owner can change its slots")
    result = await db.execute(select(Slot).join(Sheet, Slot.sheet_id == Sheet.id).where(Slot.id == slot_id, Sheet.album_id == album_id))
    slot = result.scalar_one_or_none()
    if slot is None:
        raise HTTPException(status_code=404, detail="Slot not found in this album")
    return album, slot


async def get_album_slot_layer_info(db: AsyncSession, user: User, album_id: int, slot_id: int) -> dict:
    _album, slot = await _load(db, user, album_id, slot_id)
    return view_for(slot)


async def save_album_slot_layer_info(db: AsyncSession, user: User, album_id: int, slot_id: int, body: dict) -> dict:
    album, slot = await _load(db, user, album_id, slot_id)
    instructions = dict(slot.instructions or {})
    if body.get("reset"):
        instructions.pop("layer_info_override", None)
    else:
        template = instructions.get("layer_info") or {}
        # Event-specific role narrowing happens on the template; album edits accept every known role.
        event = None
        info = build_info(
            {key: body.get(key) for key in ("placing", "rule", "edit")},
            base_name=template.get("base_name") or "",
            event=event,
        )
        if not info["valid"]:
            raise HTTPException(status_code=422, detail={"errors": info["errors"]})
        info["edited_at"] = datetime.now(timezone.utc).isoformat()
        info["edited_by"] = user.id
        instructions["layer_info_override"] = info
    slot.instructions = instructions
    await db.commit()
    await db.refresh(slot)
    return view_for(slot)
