"""Album CRUD and ATU template listing — application service over repository ports."""
from __future__ import annotations

import asyncio

from ..models.models import Album
from ..repositories.album_repository import AlbumRepository
from ..repositories.event_type_repository import EventTypeRepository
from ..schemas.album import (
    AlbumCreate,
    AlbumUpdate,
    AvailableTemplateResponse,
    CatalogSlotContent,
    LayoutTextResponse,
)
from .atu_templates import get_template as atu_get_template
from .atu_templates import list_templates as atu_list_templates
from .catalog_slots import (
    compact_slot,
    look_bucket,
    norm_orientation,
    sheet_groups,
    style_matches_look,
    template_style,
)
from .drive_catalog import (
    add_samples,
    atu_size_is_real,
    design_url_for,
    drive_for_filters,
    key_for,
    overlay_url_for,
    sample_preview_url_for,
)
from .template_set_catalog import CategoryError, parse_category
from .template_set_service import choose_template_source


class AlbumNotFoundError(Exception):
    """Raised when album_id does not resolve (maps to HTTP 404 in API layer)."""


class EventTypeNotFoundError(Exception):
    """Raised when album.event_type_id does not resolve."""


class AtuIntegrationError(Exception):
    """Raised when ATU template service fails (maps to HTTP 502)."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _layout_texts(raw: dict) -> list[LayoutTextResponse]:
    texts: list[LayoutTextResponse] = []
    for item in raw.get("texts") or []:
        if not isinstance(item, dict):
            continue
        texts.append(
            LayoutTextResponse(
                kind=item.get("kind") or "title",
                x_pct=float(item.get("x_pct", 0)),
                y_pct=float(item.get("y_pct", 0)),
                w_pct=float(item.get("w_pct", 0)),
                h_pct=float(item.get("h_pct", 0)),
                text=item.get("text") or "",
                sub=item.get("sub") or "",
                align=item.get("align") or "center",
            )
        )
    return texts


class AlbumCrudService:
    """Depends on AlbumRepository and EventTypeRepository (DIP), not raw SQL in routes."""

    def __init__(
        self,
        albums: AlbumRepository,
        events: EventTypeRepository,
        sets=None,
    ) -> None:
        self._albums = albums
        self._events = events
        self._sets = sets

    async def create_album(self, album_in: AlbumCreate, user_id: int | None) -> Album:
        db_album = Album(
            title=album_in.title,
            event_type_id=album_in.event_type_id,
            orientation=album_in.orientation,
            bit_depth=album_in.bit_depth,
            sheet_count=album_in.sheet_count,
            album_size=album_in.album_size,
            style_family=getattr(album_in, "style_family", None),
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

    async def list_available_templates(
        self,
        album_id: int,
        *,
        style_family: str | None = None,
        style_type: str | None = None,
        sheet_size: str | None = None,
        orientation: str | None = None,
        resolution_dpi: int | None = None,
        bit_depth: int | None = None,
        color_mode: str | None = None,
        include_slots: bool = True,
    ) -> list[AvailableTemplateResponse]:
        """List published admin sets first, then the live ATU catalog, then the Drive pack.

        Page sizes and slot content come from whatever the catalog returns.
        Look is applied here because ATU matches style_type exactly, while the
        studio look is Traditional / Candid / Traditional+Candid (also called both).
        Only an explicit size filter is sent to ATU so the UI can discover sizes.
        """
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise AlbumNotFoundError()
        event = await self._events.get_by_id(album.event_type_id)
        if not event:
            raise EventTypeNotFoundError()

        wanted = norm_orientation(orientation or album.orientation)
        explicit_size = sheet_size or None
        look = style_family or album.style_family
        admin_size = sheet_size or album.album_size
        admin_sets = await self._published_sets(event.slug, look, wanted, admin_size)
        if admin_sets:
            source, rows = choose_template_source(admin_sets, [])
            return rows if source == "admin" else []

        # Prefer explicit style_type; style_family is filtered in-process.
        atu_style = style_type if style_type and not style_family else None

        try:
            templates = await asyncio.to_thread(
                atu_list_templates,
                event_type=event.name,
                orientation=wanted,
                sheet_size=explicit_size,
                style_type=atu_style,
                style_family=style_family,
                resolution_dpi=resolution_dpi,
                bit_depth=bit_depth,
                color_mode=color_mode,
            )
            if not templates:
                broader = await asyncio.to_thread(
                    atu_list_templates,
                    event_type=event.name,
                    orientation=None,
                    sheet_size=explicit_size,
                    style_type=atu_style,
                    style_family=style_family,
                )
                templates = [
                    t for t in broader if norm_orientation(t.get("orientation")) == wanted
                ]
        except Exception:
            # ATU is optional until the library is deployed. The Drive pack still serves.
            templates = []

        templates = [t for t in templates if atu_size_is_real(t.get("sheet_size"))]

        recognizable = any(look_bucket(template_style(t)) != "other" for t in templates)
        filtered: list[dict] = []
        for t in templates:
            style = template_style(t)
            family = t.get("style_family") or _derive_style_family(style)
            if look:
                if _canonical_family(look) or _derive_style_family(look):
                    if not _matches_style_family(style, look, explicit=family):
                        if recognizable:
                            continue
                elif recognizable and not style_matches_look(style, look):
                    continue
            t_dpi = t.get("resolution_dpi")
            t_bit = t.get("bit_depth")
            t_mode = t.get("color_mode")
            if resolution_dpi is not None and t_dpi is not None and int(t_dpi) != int(resolution_dpi):
                continue
            if bit_depth is not None and t_bit is not None and int(t_bit) != int(bit_depth):
                continue
            if color_mode and t_mode and str(t_mode).upper() != str(color_mode).upper():
                continue
            filtered.append(t)

        details: list[dict] = [{} for _ in filtered]
        if include_slots and filtered:
            async def _one(index: int, raw_id: str) -> None:
                try:
                    details[index] = await asyncio.to_thread(atu_get_template, raw_id)
                except Exception:
                    details[index] = {}

            await asyncio.gather(
                *[_one(i, str(t.get("id"))) for i, t in enumerate(filtered)]
            )

        out: list[AvailableTemplateResponse] = []
        for t, detail in zip(filtered, details):
            style = template_style(t)
            family = t.get("style_family") or _derive_style_family(style) or look_bucket(style)
            if family == "other":
                family = style
            payload = detail or t
            canvas_w = float(payload.get("canvas_width") or t.get("canvas_width") or 0)
            canvas_h = float(payload.get("canvas_height") or t.get("canvas_height") or 0)
            raw_slots = []
            if detail:
                for group_index, slots, _sh in sheet_groups(detail):
                    for slot in slots:
                        if isinstance(slot, dict):
                            slot = {**slot}
                            brief = slot.get("slot_brief")
                            if isinstance(brief, dict) and brief.get("sheet_index") is None:
                                brief = {**brief, "sheet_index": group_index}
                                slot["slot_brief"] = brief
                            raw_slots.append(slot)
            elif t.get("slots"):
                raw_slots = [s for s in t.get("slots") if isinstance(s, dict)]
            compact = [
                CatalogSlotContent(**compact_slot(slot, canvas_w, canvas_h, i))
                for i, slot in enumerate(raw_slots)
            ]
            texts = _layout_texts(payload) or _layout_texts(t)
            sheet_count = None
            if detail:
                sheet_count = detail.get("sheet_count") or (
                    len(detail.get("sheets") or []) or None
                )
            out.append(
                AvailableTemplateResponse(
                    id=f"atu:{t.get('id')}",
                    title=t.get("title") or payload.get("title"),
                    preview_image_url=t.get("preview_url"),
                    min_sheets=int(sheet_count or 1),
                    max_sheets=int(sheet_count or 1) if sheet_count else 999,
                    orientation=norm_orientation(t.get("orientation") or wanted),
                    version="psd-blueprint-v1",
                    style_tags=[style] if style else None,
                    style_family=family,
                    style_type=style,
                    event_type=t.get("event_type") or event.name,
                    sheet_size=t.get("sheet_size"),
                    resolution_dpi=int(t["resolution_dpi"]) if t.get("resolution_dpi") is not None else None,
                    bit_depth=int(t["bit_depth"]) if t.get("bit_depth") is not None else None,
                    color_mode=t.get("color_mode"),
                    sheet_count=int(sheet_count) if sheet_count else None,
                    canvas_width=int(canvas_w) if canvas_w else None,
                    canvas_height=int(canvas_h) if canvas_h else None,
                    slots=add_samples(key_for(payload) or key_for(t), compact),
                    texts=texts or None,
                    design_image_url=design_url_for(payload) or design_url_for(t),
                    sample_preview_url=sample_preview_url_for(key_for(payload) or key_for(t)),
                    overlay_image_url=overlay_url_for(key_for(payload) or key_for(t)),
                )
            )
        if out:
            source, rows = choose_template_source([], out)
            return rows if source == "builtin" else out
        return drive_for_filters(
            orientation=wanted, sheet_size=explicit_size, look=look, event_type=event.name
        )

    async def _published_sets(self, event_slug: str | None, look: str | None, orientation: str | None, size: str | None):
        if self._sets is None or not event_slug or not look or not orientation or not size:
            return []
        try:
            category = parse_category(event=event_slug, look=look, orientation=orientation, size=size)
        except CategoryError:
            return []
        rows = await self._sets.list_sets(
            event=category["event"],
            look=category["look"],
            orientation=category["orientation"],
            size=category["size"],
            status="published",
        )
        return [
            AvailableTemplateResponse(
                id=f"set:{row.id}",
                preview_image_url=None,
                min_sheets=1,
                max_sheets=max(1, sum(1 for item in (row.files or []) if item.status == "accepted")),
                orientation=row.orientation,
                version=str(row.version),
                style_tags=[row.name],
                style_family=row.look,
                sheet_size=row.sheet_size,
                resolution_dpi=300,
                bit_depth=16,
                color_mode="RGB",
            )
            for row in rows
        ]


def _canonical_family(value: str | None) -> str | None:
    """traditional | candid | traditional_candid. ``both`` is Traditional + Candid."""
    if not value or not str(value).strip():
        return None
    compact = (
        str(value)
        .strip()
        .lower()
        .replace(" ", "")
        .replace("+", "")
        .replace("_", "")
        .replace("-", "")
        .replace("&", "")
    )
    if compact in {"traditionalcandid", "traditionalandcandid", "both"}:
        return "traditional_candid"
    if compact in {"candid", "candy"}:
        return "candid"
    if compact == "traditional":
        return "traditional"
    return None


def _derive_style_family(style_type: str | None) -> str | None:
    """Map a style label to traditional, candid, or traditional_candid."""
    if not style_type or not str(style_type).strip():
        return "candid"
    direct = _canonical_family(style_type)
    if direct:
        return direct
    text = str(style_type).strip().lower()
    has_traditional = "traditional" in text
    has_candid = "candid" in text or "candy" in text
    if has_traditional and has_candid:
        return "traditional_candid"
    if has_candid:
        return "candid"
    if has_traditional:
        return "traditional"
    return None


def _matches_style_family(
    style_type: str | None,
    family: str,
    *,
    explicit: str | None = None,
) -> bool:
    derived = explicit or _derive_style_family(style_type)
    wanted = _canonical_family(family) or _derive_style_family(family)
    return (derived or "").lower() == (wanted or "").lower()
