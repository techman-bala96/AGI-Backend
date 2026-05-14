"""Event type persistence port + SQLAlchemy adapter."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import EventType


@runtime_checkable
class EventTypeRepository(Protocol):
    async def get_by_id(self, event_type_id: int) -> EventType | None: ...
    async def list_ordered_by_name(self) -> list[EventType]: ...
    async def add(self, row: EventType) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, row: EventType) -> None: ...


class SqlAlchemyEventTypeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, event_type_id: int) -> EventType | None:
        result = await self._session.execute(select(EventType).where(EventType.id == event_type_id))
        return result.scalar_one_or_none()

    async def list_ordered_by_name(self) -> list[EventType]:
        result = await self._session.execute(select(EventType).order_by(EventType.name))
        return list(result.scalars().all())

    async def add(self, row: EventType) -> None:
        self._session.add(row)

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, row: EventType) -> None:
        await self._session.refresh(row)
