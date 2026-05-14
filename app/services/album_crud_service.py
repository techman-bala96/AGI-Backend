"""Album CRUD and ATU template listing — application service over repository ports."""
from __future__ import annotations

import asyncio

from ..models.models import Album
from ..repositories.album_repository import AlbumRepository
from ..repositories.event_type_repository import EventTypeRepository
from ..schemas.album import AlbumCreate, AlbumUpdate, AvailableTemplateResponse
from .atu_templates import list_templates as atu_list_templates


class AlbumNotFoundError(Exception):
    """Raised when album_id does not resolve (maps to HTTP 404 in API layer)."""


class EventTypeNotFoundError(Exception):
    """Raised when album.event_type_id does not resolve."""


class AtuIntegrationError(Exception):
    """Raised when ATU template service fails (maps to HTTP 502)."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class AlbumCrudService:
    """Depends on AlbumRepository and EventTypeRepository (DIP), not raw SQL in routes."""

    def __init__(
        self,
        albums: AlbumRepository,
        events: EventTypeRepository,
    ) -> None:
        self._albums = albums
        self._events = events

    async def create_album(self, album_in: AlbumCreate, user_id: int | None) -> Album:
        db_album = Album(
            title=album_in.title,
            event_type_id=album_in.event_type_id,
            orientation=album_in.orientation,
            bit_depth=album_in.bit_depth,
            sheet_count=album_in.sheet_count,
            album_size=album_in.album_size,
            status="CONFIGURING",
            user_id=user_id,
        )
        await self._albums.add(db_album)
        await self._albums.commit()
        await self._albums.refresh(db_album)
        return db_album

    async def get_album(self, album_id: int) -> Album | None:
        return await self._albums.get_by_id(album_id)

    async def update_album(self, album_id: int, payload: AlbumUpdate) -> Album | None:
        album = await self._albums.get_by_id(album_id)
        if not album:
            return None
        for k, v in payload.model_dump(exclude_unset=True).items():
            setattr(album, k, v)
        await self._albums.commit()
        await self._albums.refresh(album)
        return album

    async def list_available_templates(self, album_id: int) -> list[AvailableTemplateResponse]:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise AlbumNotFoundError()
        event = await self._events.get_by_id(album.event_type_id)
        if not event:
            raise EventTypeNotFoundError()
        try:
            templates = await asyncio.to_thread(
                atu_list_templates,
                event_type=event.name,
                orientation=album.orientation,
                sheet_size=album.album_size,
            )
        except Exception as exc:
            raise AtuIntegrationError(str(exc)) from exc
        return [
            AvailableTemplateResponse(
                id=f"atu:{t.get('id')}",
                preview_image_url=t.get("preview_url"),
                min_sheets=1,
                max_sheets=999,
                orientation=t.get("orientation", album.orientation),
                version="psd-blueprint-v1",
                style_tags=[t.get("style_type")] if t.get("style_type") else None,
            )
            for t in templates
        ]
