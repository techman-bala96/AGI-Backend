"""Identity registration persistence."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import IdentityRegistration


@runtime_checkable
class IdentityRegistrationRepository(Protocol):
    async def list_by_album(self, album_id: int) -> list[IdentityRegistration]: ...
    async def get_by_album_and_id(self, album_id: int, identity_id: int) -> IdentityRegistration | None: ...
    async def add(self, row: IdentityRegistration) -> None: ...
    async def flush(self) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, row: IdentityRegistration) -> None: ...


class SqlAlchemyIdentityRegistrationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_by_album(self, album_id: int) -> list[IdentityRegistration]:
        result = await self._session.execute(
            select(IdentityRegistration).where(IdentityRegistration.album_id == album_id)
        )
        return list(result.scalars().all())

    async def get_by_album_and_id(
        self, album_id: int, identity_id: int
    ) -> IdentityRegistration | None:
        result = await self._session.execute(
            select(IdentityRegistration).where(
                IdentityRegistration.id == identity_id,
                IdentityRegistration.album_id == album_id,
            )
        )
        return result.scalar_one_or_none()

    async def add(self, row: IdentityRegistration) -> None:
        self._session.add(row)

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, row: IdentityRegistration) -> None:
        await self._session.refresh(row)
