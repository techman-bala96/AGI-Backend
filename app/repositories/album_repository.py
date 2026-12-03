"""Album aggregate persistence port + SQLAlchemy adapter."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import Album


@runtime_checkable
class AlbumRepository(Protocol):
    """ISP: album-only persistence; callers depend on this protocol, not ORM."""

    async def get_by_id(self, album_id: int) -> Album | None: ...
    async def add(self, album: Album) -> None: ...
    async def flush(self) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, album: Album) -> None: ...
    async def list_by_statuses(self, statuses: tuple[str, ...], user_id: int | None = None) -> list[Album]: ...
    async def list_by_status(self, status: str, user_id: int | None = None) -> list[Album]: ...


class SqlAlchemyAlbumRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, album_id: int) -> Album | None:
        result = await self._session.execute(select(Album).where(Album.id == album_id))
        return result.scalar_one_or_none()

    async def add(self, album: Album) -> None:
        self._session.add(album)

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, album: Album) -> None:
        await self._session.refresh(album)

    async def list_by_statuses(self, statuses: tuple[str, ...], user_id: int | None = None) -> list[Album]:
        stmt = select(Album).where(Album.status.in_(statuses))
        if user_id is not None:
            stmt = stmt.where(Album.user_id == user_id)
        result = await self._session.execute(stmt.order_by(Album.updated_at.desc()))
        return list(result.scalars().all())

    async def list_by_status(self, status: str, user_id: int | None = None) -> list[Album]:
        stmt = select(Album).where(Album.status == status)
        if user_id is not None:
            stmt = stmt.where(Album.user_id == user_id)
        result = await self._session.execute(stmt.order_by(Album.updated_at.desc()))
        return list(result.scalars().all())
