"""Template aggregate persistence — abstract access for dependency inversion."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Template, TemplateSlot


@runtime_checkable
class TemplateRepository(Protocol):
    """Persistence port for templates (ISP: only template/slot data access)."""

    async def add(self, entity: Template) -> None: ...
    async def add_slot(self, entity: TemplateSlot) -> None: ...
    async def list_filtered(
        self,
        *,
        event_type: str | None,
        orientation: str | None,
        sheet_size: str | None,
        style_type: str | None,
        style_family: str | None = None,
        resolution_dpi: int | None = None,
        bit_depth: int | None = None,
        color_mode: str | None = None,
    ) -> list[Template]: ...
    async def get_with_slots(self, template_id: str) -> Template | None: ...
    async def get_slot(self, template_id: str, slot_name: str) -> TemplateSlot | None: ...
    async def get_by_id(self, template_id: str) -> Template | None: ...
    async def delete(self, template: Template) -> None: ...


class SqlAlchemyTemplateRepository:
    """SQLAlchemy implementation of TemplateRepository (DIP: swap for tests/fakes)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entity: Template) -> None:
        self._session.add(entity)

    async def add_slot(self, entity: TemplateSlot) -> None:
        self._session.add(entity)

    async def list_filtered(
        self,
        *,
        event_type: str | None,
        orientation: str | None,
        sheet_size: str | None,
        style_type: str | None,
        style_family: str | None = None,
        resolution_dpi: int | None = None,
        bit_depth: int | None = None,
        color_mode: str | None = None,
    ) -> list[Template]:
        stmt: Select[tuple[Template]] = select(Template).order_by(Template.created_at.desc())
        if event_type:
            stmt = stmt.where(Template.event_type == event_type)
        if orientation:
            stmt = stmt.where(Template.orientation == orientation)
        if sheet_size:
            stmt = stmt.where(Template.sheet_size == sheet_size)
        if style_type:
            stmt = stmt.where(Template.style_type == style_type)
        if style_family:
            stmt = stmt.where(Template.style_family == style_family.lower())
        if resolution_dpi is not None:
            stmt = stmt.where(Template.resolution_dpi == resolution_dpi)
        if bit_depth is not None:
            stmt = stmt.where(Template.bit_depth == bit_depth)
        if color_mode:
            stmt = stmt.where(Template.color_mode == color_mode)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_with_slots(self, template_id: str) -> Template | None:
        stmt = (
            select(Template)
            .where(Template.id == template_id)
            .options(selectinload(Template.slots))
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_slot(self, template_id: str, slot_name: str) -> TemplateSlot | None:
        stmt = select(TemplateSlot).where(
            TemplateSlot.template_id == template_id,
            TemplateSlot.slot_name == slot_name,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, template_id: str) -> Template | None:
        return await self._session.get(Template, template_id)

    async def delete(self, template: Template) -> None:
        await self._session.delete(template)
