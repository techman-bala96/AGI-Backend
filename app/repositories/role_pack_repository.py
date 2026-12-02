"""Role pack persistence."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models.models import AlbumRolePack, RolePack, RolePackRole


@runtime_checkable
class RolePackRepository(Protocol):
    async def list_packs(self) -> list[RolePack]: ...
    async def get_by_slug(self, slug: str) -> RolePack | None: ...
    async def get_by_id(self, pack_id: int) -> RolePack | None: ...
    async def add_pack(self, pack: RolePack) -> None: ...
    async def add_role(self, role: RolePackRole) -> None: ...
    async def get_role(self, role_id: int) -> RolePackRole | None: ...
    async def list_album_packs(self, album_id: int) -> list[AlbumRolePack]: ...
    async def set_album_packs(self, album_id: int, pack_ids: list[int], primary_id: int | None) -> None: ...
    async def count_packs(self) -> int: ...
    async def commit(self) -> None: ...
    async def flush(self) -> None: ...
    async def refresh(self, entity) -> None: ...


class SqlAlchemyRolePackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_packs(self) -> list[RolePack]:
        result = await self._session.execute(
            select(RolePack).options(selectinload(RolePack.roles)).order_by(RolePack.slug)
        )
        return list(result.scalars().unique().all())

    async def get_by_slug(self, slug: str) -> RolePack | None:
        result = await self._session.execute(
            select(RolePack)
            .where(RolePack.slug == slug)
            .options(selectinload(RolePack.roles))
        )
        return result.scalars().unique().first()

    async def get_by_id(self, pack_id: int) -> RolePack | None:
        result = await self._session.execute(
            select(RolePack)
            .where(RolePack.id == pack_id)
            .options(selectinload(RolePack.roles))
        )
        return result.scalars().unique().first()

    async def add_pack(self, pack: RolePack) -> None:
        self._session.add(pack)

    async def add_role(self, role: RolePackRole) -> None:
        self._session.add(role)

    async def get_role(self, role_id: int) -> RolePackRole | None:
        return await self._session.get(RolePackRole, role_id)

    async def list_album_packs(self, album_id: int) -> list[AlbumRolePack]:
        result = await self._session.execute(
            select(AlbumRolePack).where(AlbumRolePack.album_id == album_id)
        )
        return list(result.scalars().all())

    async def set_album_packs(self, album_id: int, pack_ids: list[int], primary_id: int | None) -> None:
        existing = await self.list_album_packs(album_id)
        for row in existing:
            await self._session.delete(row)
        await self._session.flush()
        for pid in pack_ids:
            self._session.add(
                AlbumRolePack(
                    album_id=album_id,
                    role_pack_id=pid,
                    is_primary=(pid == primary_id) if primary_id else (pid == pack_ids[0]),
                )
            )

    async def count_packs(self) -> int:
        result = await self._session.execute(select(RolePack.id))
        return len(list(result.scalars().all()))

    async def commit(self) -> None:
        await self._session.commit()

    async def flush(self) -> None:
        await self._session.flush()

    async def refresh(self, entity) -> None:
        await self._session.refresh(entity)
