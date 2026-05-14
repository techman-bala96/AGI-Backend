"""Sheet and slot persistence for album layouts."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import Sheet, Slot


@runtime_checkable
class SheetSlotRepository(Protocol):
    async def get_slot_by_id(self, slot_id: int) -> Slot | None: ...
    async def slot_exists(self, slot_id: int) -> bool: ...
    async def list_sheets_for_album_ordered(self, album_id: int) -> list[Sheet]: ...
    async def list_slots_for_sheet_ordered(self, sheet_id: int) -> list[Slot]: ...
    async def add_sheet(self, sheet: Sheet) -> None: ...
    async def add_slot(self, slot: Slot) -> None: ...
    async def flush(self) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, entity: Sheet | Slot) -> None: ...


class SqlAlchemySheetSlotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_slot_by_id(self, slot_id: int) -> Slot | None:
        return await self._session.get(Slot, slot_id)

    async def slot_exists(self, slot_id: int) -> bool:
        s = await self.get_slot_by_id(slot_id)
        return s is not None

    async def list_sheets_for_album_ordered(self, album_id: int) -> list[Sheet]:
        result = await self._session.execute(
            select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order)
        )
        return list(result.scalars().all())

    async def list_slots_for_sheet_ordered(self, sheet_id: int) -> list[Slot]:
        result = await self._session.execute(
            select(Slot).where(Slot.sheet_id == sheet_id).order_by(Slot.z_index)
        )
        return list(result.scalars().all())

    async def add_sheet(self, sheet: Sheet) -> None:
        self._session.add(sheet)

    async def add_slot(self, slot: Slot) -> None:
        self._session.add(slot)

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, entity: Sheet | Slot) -> None:
        await self._session.refresh(entity)
