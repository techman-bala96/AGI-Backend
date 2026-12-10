"""The real 15×28 Drive PSD pack.

These five sheets are the only print templates that exist until the
50-per-category library is on the ATU catalog. Generated sizes such as
12×30 and 12×36 are not part of this pack and are not returned.

Every visible photo area of each PSD is a slot, with its visible outline as the
mask. The geometry is read from ``static/drive/real_psd_slots.json``, which is
written from the same PSD pass as the ATU blueprints, so both copies match.
``design-<key>.png`` is the PSD's own composite: background, text, decorations
and the empty photo areas, exactly as designed.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from ..core.config import settings
from ..schemas.album import AvailableTemplateResponse, CatalogSlotContent
from .slot_mask import rect_mask

DRIVE_DIR = Path(__file__).resolve().parent.parent / "static" / "drive"
SHEET_KEYS = ["15x28-1_1", "15x28-1_5", "15x28-1_6", "15x28-1_9", "15x28-1_10"]

# Sizes the unfinished generator emitted. They are not real Drive sheets.
# Set CATALOG_REAL_SIZES=* once the 50-per-category library is the ATU source.
PLACEHOLDER_SIZES = {"12x30", "12x36", "12x24", "12x18", "10x15", "16x12", "8x10"}


def norm_size(value: str | None) -> str:
    return (value or "").lower().replace("×", "x").replace(" ", "")


def real_sizes() -> set[str] | None:
    """None means every ATU size is trusted (library has landed)."""
    raw = (getattr(settings, "CATALOG_REAL_SIZES", "15x28") or "15x28").strip()
    if raw == "*":
        return None
    return {norm_size(part) for part in raw.split(",") if part.strip()}


def atu_size_is_real(sheet_size: str | None) -> bool:
    allowed = real_sizes()
    if allowed is None:
        return True
    return norm_size(sheet_size) in allowed


@lru_cache(maxsize=1)
def sheet_data() -> dict:
    path = DRIVE_DIR / "real_psd_slots.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def _preview(filename: str) -> str:
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{settings.API_V1_STR}/catalog/previews/{filename}"


_KEY = re.compile(r"15x28-1[_-](\d+)\b")


def sheet_key(value: str | None) -> str | None:
    """'drive:15x28-1-9', 'drive/15x28-1_9' or a fixture path -> '15x28-1_9'."""
    m = _KEY.search(str(value or ""))
    return f"15x28-1_{m.group(1)}" if m else None


def key_for(template: dict | None) -> str | None:
    """Sheet key of a real Drive sheet (ATU detail/list item or drive id)."""
    if not isinstance(template, dict):
        return None
    for field in ("library_key", "folder_path", "id"):
        key = sheet_key(template.get(field))
        if key and (DRIVE_DIR / f"design-{key}.png").is_file():
            return key
    return None


def design_url_for(template: dict | None) -> str | None:
    """Design artwork URL for a real Drive sheet (ATU detail/list item or drive id)."""
    key = key_for(template)
    return _preview(f"design-{key}.png") if key else None


def overlay_url_for(key: str | None) -> str | None:
    """PSD text and ornaments that sit above the photos, as a transparent PNG (only some sheets have any)."""
    return _preview(f"overlay-{key}.png") if key and (DRIVE_DIR / f"overlay-{key}.png").is_file() else None


def sample_preview_url_for(key: str | None) -> str | None:
    """The sheet filled with real wedding sample photos (scripts/build_real_previews.py)."""
    return _preview(f"filled-{key}.jpg") if key and (DRIVE_DIR / f"filled-{key}.jpg").is_file() else None


@lru_cache(maxsize=1)
def sample_fills() -> dict:
    path = DRIVE_DIR / "sample_fills.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def add_samples(key: str | None, slots: list[CatalogSlotContent]) -> list[CatalogSlotContent]:
    """Attach the sample photo and crop shown in the sample preview to each slot."""
    fills = sample_fills().get(key or "", {})
    for slot in slots:
        if slot.slot_id in fills:
            slot.sample = fills[slot.slot_id]
    return slots


def _slots(key: str) -> list[CatalogSlotContent]:
    out = []
    for i, slot in enumerate(sheet_data().get(key, {}).get("slots", []), 1):
        box = slot["bbox_norm"]
        out.append(
            CatalogSlotContent(
                slot_id=slot["slot_id"],
                x_pct=box["x"] * 100,
                y_pct=box["y"] * 100,
                width_pct=box["w"] * 100,
                height_pct=box["h"] * 100,
                z_index=int(slot.get("z_index", i)),
                instruction_text=f"Photo area {i:02d}.",
                sheet_index=0,
                sheet_kind="spread",
                mask=slot.get("mask") or rect_mask(),
            )
        )
    return out


def _sheet(key: str) -> AvailableTemplateResponse:
    data = sheet_data().get(key, {})
    canvas = data.get("canvas") or {"width": 8400, "height": 4500}
    design = f"design-{key}.png"
    return AvailableTemplateResponse(
        id=f"drive:{key.replace('_', '-')}",
        title=f"Wedding 15×28 · Sheet {SHEET_KEYS.index(key) + 1}",
        preview_image_url=_preview(f"{key}.png"),
        design_image_url=_preview(design) if (DRIVE_DIR / design).is_file() else None,
        sample_preview_url=sample_preview_url_for(key),
        overlay_image_url=overlay_url_for(key),
        min_sheets=1,
        max_sheets=1,
        orientation="LANDSCAPE",
        version="drive-15x28",
        style_tags=["traditional", "candid"],
        style_family="both",
        style_type=data.get("source_psd") or key,
        event_type="Wedding",
        sheet_size="15x28",
        resolution_dpi=300,
        bit_depth=16,
        color_mode="RGB",
        sheet_count=1,
        canvas_width=int(canvas["width"]),
        canvas_height=int(canvas["height"]),
        slots=add_samples(key, _slots(key)),
    )


def drive_templates() -> list[AvailableTemplateResponse]:
    """Five real 15×28 landscape Drive sheets."""
    return [_sheet(key) for key in SHEET_KEYS if key in sheet_data()]


def _is_traditional_candid(look: str | None) -> bool:
    compact = "".join(ch for ch in (look or "").lower() if ch.isalpha())
    return compact in {"both", "traditionalcandid", "traditionalandcandid"}


def drive_for_filters(
    *,
    orientation: str | None,
    sheet_size: str | None,
    look: str | None,
    event_type: str | None = None,
) -> list[AvailableTemplateResponse]:
    """The five Drive sheets belong to exactly one category.

    Wedding, Traditional + Candid, Landscape, 15x28. Any other combination gets none.
    """
    if (event_type or "").strip().lower() != "wedding":
        return []
    if not _is_traditional_candid(look):
        return []
    if not orientation or not orientation.upper().startswith("LAND"):
        return []
    size = norm_size(sheet_size)
    if size and size != "15x28":
        return []
    return drive_templates()


def drive_detail(template_id: str) -> dict | None:
    """ATU-shaped detail so template selection can build real holes."""
    key = template_id.split("drive:", 1)[-1]
    match = next((t for t in drive_templates() if t.id == f"drive:{key}"), None)
    if not match:
        return None
    slots = []
    for slot in match.slots:
        slots.append(
            {
                "slot_name": slot.slot_id,
                "bbox_norm": {
                    "x": slot.x_pct / 100,
                    "y": slot.y_pct / 100,
                    "w": slot.width_pct / 100,
                    "h": slot.height_pct / 100,
                },
                "instruction_text": slot.instruction_text,
                "slot_brief": {
                    "must_include_roles": slot.must_include_roles,
                    "min_faces": slot.min_faces,
                    "max_faces": slot.max_faces,
                    "scene_type": slot.scene_type,
                    "sheet_kind": "spread",
                    "sheet_index": 0,
                },
                "z_index": slot.z_index,
                "mask": slot.mask or rect_mask(),
            }
        )
    return {
        "id": key,
        "canvas_width": 8400,
        "canvas_height": 4500,
        "orientation": "Landscape",
        "sheet_size": "15x28",
        "style_type": match.style_type,
        "preview_url": match.preview_image_url,
        "design_url": match.design_image_url,
        "overlay_url": match.overlay_image_url,
        "slots": slots,
        "sheets": [{"sheet_index": 0, "sheet_kind": "spread", "slots": slots}],
        "sheet_count": 1,
    }
