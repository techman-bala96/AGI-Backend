"""Event type catalog use-cases."""
from fastapi import HTTPException

from ..models.models import EventType
from ..repositories.event_type_repository import EventTypeRepository
from ..schemas.album import EventTypeCreate


class EventTypeService:
    def __init__(self, events: EventTypeRepository) -> None:
        self._events = events

    async def list_all(self) -> list[EventType]:
        return await self._events.list_ordered_by_name()

    async def get_by_id(self, event_type_id: int) -> EventType:
        row = await self._events.get_by_id(event_type_id)
        if not row:
            raise HTTPException(status_code=404, detail="Event type not found")
        return row

    async def create(self, payload: EventTypeCreate) -> EventType:
        obj = EventType(
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
        )
        await self._events.add(obj)
        await self._events.commit()
        await self._events.refresh(obj)
        return obj
