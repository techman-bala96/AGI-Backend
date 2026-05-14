"""User persistence port + SQLAlchemy adapter."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import User


@runtime_checkable
class UserRepository(Protocol):
    async def get_active_by_id(self, user_id: int) -> User | None: ...
    async def get_active_by_email(self, email: str) -> User | None: ...
    async def get_by_email(self, email: str) -> User | None: ...
    async def email_exists(self, email: str) -> bool: ...
    async def add(self, user: User) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, user: User) -> None: ...


class SqlAlchemyUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active_by_id(self, user_id: int) -> User | None:
        result = await self._session.execute(
            select(User).where(User.id == user_id, User.is_active == True)
        )
        return result.scalar_one_or_none()

    async def get_active_by_email(self, email: str) -> User | None:
        result = await self._session.execute(
            select(User).where(User.email == email, User.is_active == True)
        )
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        result = await self._session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def email_exists(self, email: str) -> bool:
        u = await self.get_by_email(email)
        return u is not None

    async def add(self, user: User) -> None:
        self._session.add(user)

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, user: User) -> None:
        await self._session.refresh(user)
