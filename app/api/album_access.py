"""Album access check shared by the upload and edit routes."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import Album, User


async def owned_album(db: AsyncSession, album_id: int, user: User) -> Album:
    """The album, when this signed-in user may work on it. Others get 404 so ids are not revealed."""
    album = await db.get(Album, album_id)
    role = str(getattr(user, "role", "") or "").upper()
    if album is None or not (role in {"ADMIN", "OWNER"} or album.user_id is None or album.user_id == user.id):
        raise HTTPException(status_code=404, detail="Album not found")
    return album
