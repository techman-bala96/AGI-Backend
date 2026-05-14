"""Persistence operations used by export/render pipeline."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models.models import Album, Image as DBImage, RenderJob, Sheet


@runtime_checkable
class ExportRepository(Protocol):
    async def get_album(self, album_id: int) -> Album | None: ...
    async def get_render_job(self, job_id: int) -> RenderJob | None: ...
    async def commit(self) -> None: ...
    async def sheets_with_slots_for_album(self, album_id: int) -> list[Sheet]: ...
    async def get_image(self, image_id: int) -> DBImage | None: ...


class SqlAlchemyExportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_album(self, album_id: int) -> Album | None:
        result = await self._session.execute(select(Album).where(Album.id == album_id))
        return result.scalar_one_or_none()

    async def get_render_job(self, job_id: int) -> RenderJob | None:
        return await self._session.get(RenderJob, job_id)

    async def commit(self) -> None:
        await self._session.commit()

    async def sheets_with_slots_for_album(self, album_id: int) -> list[Sheet]:
        result = await self._session.execute(
            select(Sheet)
            .where(Sheet.album_id == album_id)
            .order_by(Sheet.order)
            .options(selectinload(Sheet.slots))
        )
        return list(result.scalars().all())

    async def get_image(self, image_id: int) -> DBImage | None:
        return await self._session.get(DBImage, image_id)


class SqlAlchemyRenderJobFailureRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_job(self, job_id: int) -> RenderJob | None:
        return await self._session.get(RenderJob, job_id)

    async def get_album(self, album_id: int) -> Album | None:
        result = await self._session.execute(select(Album).where(Album.id == album_id))
        return result.scalar_one_or_none()

    async def commit(self) -> None:
        await self._session.commit()
