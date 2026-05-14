"""Render job persistence."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import RenderJob


@runtime_checkable
class RenderJobRepository(Protocol):
    async def list_by_album_desc(self, album_id: int) -> list[RenderJob]: ...
    async def add(self, job: RenderJob) -> None: ...
    async def get_by_id(self, job_id: int) -> RenderJob | None: ...
    async def latest_completed_for_album(self, album_id: int) -> RenderJob | None: ...
    async def commit(self) -> None: ...
    async def refresh(self, job: RenderJob) -> None: ...


class SqlAlchemyRenderJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_by_album_desc(self, album_id: int) -> list[RenderJob]:
        result = await self._session.execute(
            select(RenderJob)
            .where(RenderJob.album_id == album_id)
            .order_by(RenderJob.created_at.desc())
        )
        return list(result.scalars().all())

    async def add(self, job: RenderJob) -> None:
        self._session.add(job)

    async def get_by_id(self, job_id: int) -> RenderJob | None:
        return await self._session.get(RenderJob, job_id)

    async def latest_completed_for_album(self, album_id: int) -> RenderJob | None:
        result = await self._session.execute(
            select(RenderJob)
            .where(RenderJob.album_id == album_id, RenderJob.status == "COMPLETED")
            .order_by(RenderJob.finished_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, job: RenderJob) -> None:
        await self._session.refresh(job)
