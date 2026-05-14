"""Slot rule persistence."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import SlotRule


@runtime_checkable
class SlotRuleRepository(Protocol):
    async def add(self, rule: SlotRule) -> None: ...
    async def get_by_slot_id(self, slot_id: int) -> SlotRule | None: ...
    async def get_by_id(self, rule_id: int) -> SlotRule | None: ...
    async def delete(self, rule: SlotRule) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, rule: SlotRule) -> None: ...


class SqlAlchemySlotRuleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, rule: SlotRule) -> None:
        self._session.add(rule)

    async def get_by_slot_id(self, slot_id: int) -> SlotRule | None:
        result = await self._session.execute(select(SlotRule).where(SlotRule.slot_id == slot_id))
        return result.scalar_one_or_none()

    async def get_by_id(self, rule_id: int) -> SlotRule | None:
        return await self._session.get(SlotRule, rule_id)

    async def delete(self, rule: SlotRule) -> None:
        await self._session.delete(rule)

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, rule: SlotRule) -> None:
        await self._session.refresh(rule)
