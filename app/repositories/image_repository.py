"""Image, face, and detected-object persistence."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.orm import defer
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.models import DetectedObject, Face, Image


@runtime_checkable
class ImageRepository(Protocol):
    async def get_by_id(self, image_id: int) -> Image | None: ...
    async def get_by_album_and_id(self, album_id: int, image_id: int) -> Image | None: ...
    async def list_by_album(self, album_id: int) -> list[Image]: ...
    async def add(self, image: Image) -> None: ...
    async def add_face(self, face: Face) -> None: ...
    async def add_object(self, obj: DetectedObject) -> None: ...
    async def flush(self) -> None: ...
    async def commit(self) -> None: ...
    async def refresh(self, image: Image) -> None: ...
    async def list_analyzed_by_album_with_scene_embedding(self, album_id: int) -> list[Image]: ...
    async def faces_by_ids(self, face_ids: list[int]) -> list[Face]: ...
    async def list_faces_for_image_ids(self, image_ids: list[int]) -> list[Face]: ...


class SqlAlchemyImageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, image_id: int) -> Image | None:
        result = await self._session.execute(
            select(Image).options(defer(Image.scene_embedding)).where(Image.id == image_id)
        )
        return result.scalar_one_or_none()

    async def get_by_album_and_id(self, album_id: int, image_id: int) -> Image | None:
        result = await self._session.execute(
            select(Image).where(Image.id == image_id, Image.album_id == album_id)
        )
        return result.scalar_one_or_none()

    async def list_by_album(self, album_id: int) -> list[Image]:
        result = await self._session.execute(
            select(Image).options(defer(Image.scene_embedding)).where(Image.album_id == album_id)
        )
        return list(result.scalars().all())

    async def add(self, image: Image) -> None:
        self._session.add(image)

    async def add_face(self, face: Face) -> None:
        self._session.add(face)

    async def add_object(self, obj: DetectedObject) -> None:
        self._session.add(obj)

    async def flush(self) -> None:
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def refresh(self, image: Image) -> None:
        await self._session.refresh(image)

    async def list_analyzed_by_album_with_scene_embedding(self, album_id: int) -> list[Image]:
        result = await self._session.execute(
            select(Image).where(Image.album_id == album_id, Image.status == "ANALYZED")
        )
        return [img for img in result.scalars().all() if img.scene_embedding is not None]

    async def faces_by_ids(self, face_ids: list[int]) -> list[Face]:
        if not face_ids:
            return []
        result = await self._session.execute(select(Face).where(Face.id.in_(face_ids)))
        return list(result.scalars().all())

    async def list_faces_for_image_ids(self, image_ids: list[int]) -> list[Face]:
        if not image_ids:
            return []
        result = await self._session.execute(select(Face).where(Face.image_id.in_(image_ids)))
        return list(result.scalars().all())
