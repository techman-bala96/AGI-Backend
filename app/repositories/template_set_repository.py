"""Persistence for admin template sets."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models.models import TemplateSet, TemplateSetFile


class SqlAlchemyTemplateSetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, row: TemplateSet) -> None:
        self._session.add(row)

    async def add_file(self, row: TemplateSetFile) -> None:
        self._session.add(row)

    async def commit(self) -> None:
        await self._session.commit()

    async def flush(self) -> None:
        await self._session.flush()

    async def refresh(self, row: TemplateSet) -> None:
        await self._session.refresh(row)

    async def get(self, set_id: int) -> TemplateSet | None:
        result = await self._session.execute(
            select(TemplateSet).where(TemplateSet.id == set_id).options(selectinload(TemplateSet.files))
        )
        return result.scalar_one_or_none()

    async def get_file(self, set_id: int, file_id: int) -> TemplateSetFile | None:
        result = await self._session.execute(
            select(TemplateSetFile).where(TemplateSetFile.set_id == set_id, TemplateSetFile.id == file_id)
        )
        return result.scalar_one_or_none()

    async def list_sets(
        self,
        *,
        event: str | None = None,
        look: str | None = None,
        orientation: str | None = None,
        size: str | None = None,
        status: str | None = None,
        viewer_id: int | None = None,
        enforce_visibility: bool = True,
    ) -> list[TemplateSet]:
        query = select(TemplateSet).options(selectinload(TemplateSet.files)).order_by(TemplateSet.id.desc())
        if enforce_visibility:
            # Private sets are seen by their owner only; global (admin) sets by everyone.
            from sqlalchemy import or_

            query = query.where(
                or_(
                    TemplateSet.visibility.is_(None),
                    TemplateSet.visibility != "private",
                    TemplateSet.owner_user_id == viewer_id,
                )
            )
        if event:
            query = query.where(TemplateSet.event_slug == event)
        if look:
            query = query.where(TemplateSet.look == look)
        if orientation:
            query = query.where(TemplateSet.orientation == orientation)
        if size:
            query = query.where(TemplateSet.sheet_size == size)
        if status:
            query = query.where(TemplateSet.status == status)
        result = await self._session.execute(query)
        return list(result.scalars().unique().all())

    async def newest_published(
        self,
        *,
        event: str,
        look: str,
        orientation: str,
        size: str,
    ) -> TemplateSet | None:
        result = await self._session.execute(
            select(TemplateSet)
            .where(
                TemplateSet.event_slug == event,
                TemplateSet.look == look,
                TemplateSet.orientation == orientation,
                TemplateSet.sheet_size == size,
                TemplateSet.status == "published",
            )
            .options(selectinload(TemplateSet.files))
            .order_by(TemplateSet.published_at.desc(), TemplateSet.id.desc())
        )
        return result.scalars().first()

    async def delete(self, row: TemplateSet) -> None:
        await self._session.delete(row)
        await self._session.commit()
