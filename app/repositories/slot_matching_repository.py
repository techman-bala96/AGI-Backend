"""Load persisted data for slot matching (keeps matching service free of raw SQL)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, selectinload

from ..models.models import Face, IdentityRegistration, Image, Sheet, Slot, SlotRule


@dataclass
class SlotMatchingContext:
    identities: list[IdentityRegistration]
    slots: list[Slot]
    images: list[Image]
    rules_by_slot: dict[int, SlotRule]


@runtime_checkable
class SlotMatchingRepository(Protocol):
    async def load_context(self, album_id: int) -> SlotMatchingContext: ...
    async def commit(self) -> None: ...


class SqlAlchemySlotMatchingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load_context(self, album_id: int) -> SlotMatchingContext:
        ident_result = await self._session.execute(
            select(IdentityRegistration)
            .options(defer(IdentityRegistration.face_embeddings_avg))
            .where(IdentityRegistration.album_id == album_id)
        )
        identities = list(ident_result.scalars().all())

        slot_query = (
            select(Slot)
            .join(Sheet)
            .where(Sheet.album_id == album_id)
            .order_by(Sheet.order, Slot.z_index)
        )
        slots = list((await self._session.execute(slot_query)).scalars().all())

        img_query = (
            select(Image)
            .where(Image.album_id == album_id, Image.status.in_(["ANALYZED", "UPLOADED"]))
            .options(
                defer(Image.scene_embedding),
                selectinload(Image.faces).options(defer(Face.embedding)),
                selectinload(Image.objects),
            )
        )
        images = list((await self._session.execute(img_query)).scalars().all())

        slot_ids = [s.id for s in slots]
        rules_by_slot: dict[int, SlotRule] = {}
        if slot_ids:
            rule_result = await self._session.execute(
                select(SlotRule).where(SlotRule.slot_id.in_(slot_ids))
            )
            for r in rule_result.scalars().all():
                rules_by_slot[r.slot_id] = r

        return SlotMatchingContext(
            identities=identities,
            slots=slots,
            images=images,
            rules_by_slot=rules_by_slot,
        )

    async def commit(self) -> None:
        await self._session.commit()
