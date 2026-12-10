"""Built-in Drive sheet catalog (currently empty).

The bundled Drive sheets were removed, so no built-in templates are offered.
The helpers stay so the rest of the app keeps working with an empty catalog.
"""
from __future__ import annotations

from pathlib import Path

from ..core.config import settings
from ..schemas.album import AvailableTemplateResponse, CatalogSlotContent
from .slot_mask import read_psd_masks, rect_mask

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


def drive_templates() -> list[AvailableTemplateResponse]:
    """No built-in Drive sheets are bundled."""
    return []


def drive_for_filters(
    *,
    orientation: str | None,
    sheet_size: str | None,
    look: str | None,
) -> list[AvailableTemplateResponse]:
    if orientation and orientation.upper().startswith("PORT"):
        return []
    size = norm_size(sheet_size)
    if size and size != "15x28":
        return []
    _ = look
    return drive_templates()


def _mask_for(template_key: str, slot_id: str) -> dict:
    """PSD layer mask when the file is beside the preview, otherwise the photo window."""
    psd = Path(__file__).resolve().parent.parent / "static" / "drive" / f"{template_key}.psd"
    if psd.is_file():
        for mask in read_psd_masks(psd):
            if slot_id.lower() in (mask.get("name") or "").lower():
                return {"kind": mask["kind"], "points": mask["points"]}
        found = read_psd_masks(psd)
        if found:
            return {"kind": found[0]["kind"], "points": found[0]["points"]}
    return rect_mask()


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
                "mask": _mask_for(key, slot.slot_id),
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
        "slots": slots,
        "sheets": [{"sheet_index": 0, "sheet_kind": "spread", "slots": slots}],
        "sheet_count": 1,
    }
