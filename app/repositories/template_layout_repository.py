"""AGI in-app Template + TemplateSheet persistence (not ATU PSD service)."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import Template, TemplateSheet


@runtime_checkable
class TemplateLayoutRepository(Protocol):
    async def add_template(self, template: Template) -> None: ...
    async def add_template_sheet(self, sheet: TemplateSheet) -> None: ...
    async def flush(self) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, template: Template) -> None: ...
    async def list_sheets_ordered(self, template_id: int) -> list[TemplateSheet]: ...
    async def get_template_by_id(self, template_id: int) -> Template | None: ...
    async def list_templates_filtered(
        self,
        event_type_id: int | None,
        orientation: str | None,
    ) -> list[Template]: ...


class SqlAlchemyTemplateLayoutRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_template(self, template: Template) -> None:
        self._session.add(template)

    async def add_template_sheet(self, sheet: TemplateSheet) -> None:
        self._session.add(sheet)

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, template: Template) -> None:
        await self._session.refresh(template)

    async def list_sheets_ordered(self, template_id: int) -> list[TemplateSheet]:
        result = await self._session.execute(
            select(TemplateSheet)
            .where(TemplateSheet.template_id == template_id)
            .order_by(TemplateSheet.sheet_index)
        )
        return list(result.scalars().all())

    async def get_template_by_id(self, template_id: int) -> Template | None:
        return await self._session.get(Template, template_id)

    async def list_templates_filtered(
        self,
        event_type_id: int | None,
        orientation: str | None,
    ) -> list[Template]:
        q = select(Template)
        if event_type_id is not None:
            q = q.where(Template.event_type_id == event_type_id)
        if orientation is not None:
            q = q.where(Template.orientation == orientation)
        q = q.order_by(Template.id)
        result = await self._session.execute(q)
        return list(result.scalars().all())
