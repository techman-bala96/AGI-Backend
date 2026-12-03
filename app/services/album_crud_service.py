"""Album CRUD and ATU template listing — application service over repository ports."""
from __future__ import annotations

import asyncio

from ..models.models import Album
from ..repositories.album_repository import AlbumRepository
from ..repositories.event_type_repository import EventTypeRepository
from ..schemas.album import AlbumCreate, AlbumUpdate, AvailableTemplateResponse
from .atu_templates import list_templates as atu_list_templates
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



def _catalog_layout(t: dict):
    from ..schemas.album import CatalogSlotResponse, LayoutTextResponse
    canvas_w = float(t.get("canvas_width") or 1) or 1
    canvas_h = float(t.get("canvas_height") or 1) or 1
    slots = []
    for idx, raw in enumerate(t.get("slots") or []):
        brief = raw.get("slot_brief") or {}
        bbox_n = raw.get("bbox_norm") or {}
        bbox = raw.get("bbox") or {}
        x = float(bbox_n.get("x", float(bbox.get("x", 0)) / canvas_w)) * 100.0
        y = float(bbox_n.get("y", float(bbox.get("y", 0)) / canvas_h)) * 100.0
        w = float(bbox_n.get("w", float(bbox.get("w", 0)) / canvas_w)) * 100.0
        h = float(bbox_n.get("h", float(bbox.get("h", 0)) / canvas_h)) * 100.0
        slots.append(CatalogSlotResponse(
            slot_id=raw.get("slot_name") or f"slot_{idx}",
            x_pct=x, y_pct=y, width_pct=w, height_pct=h,
            z_index=int(raw.get("z_index", idx)),
            instruction_text=raw.get("instruction_text"),
            must_include_roles=brief.get("must_include_roles") or None,
            must_exclude_roles=brief.get("must_exclude_roles") or None,
            min_faces=brief.get("min_faces"),
            max_faces=brief.get("max_faces"),
            scene_type=brief.get("scene_type"),
            chapter=brief.get("chapter"),
            pose_type=brief.get("pose_type"),
            required_objects=brief.get("required_objects") or None,
            requirement=brief.get("requirement"),
            shot_type=brief.get("shot_type"),
            label=brief.get("label"),
        ))
    texts = []
    for raw in t.get("texts") or []:
        texts.append(LayoutTextResponse(
            kind=raw.get("kind") or "title",
            x_pct=float(raw.get("x_pct", 0)),
            y_pct=float(raw.get("y_pct", 0)),
            w_pct=float(raw.get("w_pct", 0)),
            h_pct=float(raw.get("h_pct", 0)),
            text=raw.get("text") or "",
            sub=raw.get("sub") or "",
            align=raw.get("align") or "center",
        ))
    return slots, texts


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
        resolution_dpi: int | None = None,
        bit_depth: int | None = None,
        color_mode: str | None = None,
    ) -> list[AvailableTemplateResponse]:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise AlbumNotFoundError()
        event = await self._events.get_by_id(album.event_type_id)
        if not event:
            raise EventTypeNotFoundError()

        effective_sheet_size = sheet_size or album.album_size
        wanted_look = style_family or album.style_family
        admin_sets = await self._published_sets(event.slug, wanted_look, album.orientation, effective_sheet_size)
        if admin_sets:
            source, rows = choose_template_source(admin_sets, [])
            return rows if source == "admin" else []
        # Prefer explicit style_type; style_family is filtered in-process (ATU exact-matches style_type).
        atu_style = style_type if style_type and not style_family else None

        try:
            templates = await asyncio.to_thread(
                atu_list_templates,
                event_type=event.name,
                orientation=album.orientation,
                sheet_size=effective_sheet_size,
                style_type=atu_style,
                style_family=style_family,
                resolution_dpi=resolution_dpi,
                bit_depth=bit_depth,
                color_mode=color_mode,
            )
        except Exception as exc:
            raise AtuIntegrationError(str(exc)) from exc

        out: list[AvailableTemplateResponse] = []
        for t in templates:
            raw_style = t.get("style_type")
            family = t.get("style_family") or _derive_style_family(raw_style)
            if style_family and not _matches_style_family(raw_style, style_family, explicit=family):
                continue
            # Soft-filter dpi / bit when ATU (or future fields) include them
            t_dpi = t.get("resolution_dpi")
            t_bit = t.get("bit_depth")
            t_mode = t.get("color_mode")
            if resolution_dpi is not None and t_dpi is not None and int(t_dpi) != int(resolution_dpi):
                continue
            if bit_depth is not None and t_bit is not None and int(t_bit) != int(bit_depth):
                continue
            if color_mode and t_mode and str(t_mode).upper() != str(color_mode).upper():
                continue
            slots, texts = _catalog_layout(t)
            out.append(
                AvailableTemplateResponse(
                    id=f"atu:{t.get('id')}",
                    preview_image_url=t.get("preview_url"),
                    min_sheets=1,
                    max_sheets=999,
                    orientation=t.get("orientation", album.orientation),
                    version="psd-blueprint-v1",
                    style_tags=[raw_style] if raw_style else None,
                    style_family=family,
                    sheet_size=t.get("sheet_size") or effective_sheet_size,
                    resolution_dpi=int(t_dpi) if t_dpi is not None else None,
                    bit_depth=int(t_bit) if t_bit is not None else None,
                    color_mode=t_mode,
                    event_type=t.get("event_type"),
                    style_type=raw_style,
                    canvas_width=t.get("canvas_width"),
                    canvas_height=t.get("canvas_height"),
                    slots=slots or None,
                    texts=texts or None,
                )
            )
        source, rows = choose_template_source([], out)
        return rows if source == "builtin" else []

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
    return "candid"


def _matches_style_family(
    style_type: str | None,
    family: str,
    *,
    explicit: str | None = None,
) -> bool:
    derived = explicit or _derive_style_family(style_type)
    wanted = _canonical_family(family) or _derive_style_family(family)
    return (derived or "").lower() == (wanted or "").lower()
