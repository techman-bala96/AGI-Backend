"""The real 15×28 Drive PSD pack.

These five sheets are the only print templates that exist until the
50-per-category library is on the ATU catalog. Generated sizes such as
12×30 and 12×36 are not part of this pack and are not returned.

Each hole is a percentage of the landscape spread, read from the PSD preview.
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


def _slot(slot_id: str, x: float, y: float, w: float, h: float, roles: list[str], faces: int, text: str, scene: str | None = None) -> CatalogSlotContent:
    return CatalogSlotContent(
        slot_id=slot_id,
        x_pct=x,
        y_pct=y,
        width_pct=w,
        height_pct=h,
        instruction_text=text,
        sheet_index=0,
        sheet_kind="spread",
        must_include_roles=roles,
        min_faces=faces,
        max_faces=faces,
        scene_type=scene or ("portrait" if faces <= 1 else "couple" if faces == 2 else "group"),
    )


def _preview(filename: str) -> str:
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}{settings.API_V1_STR}/catalog/previews/{filename}"


def _sheet(
    key: str,
    filename: str,
    title: str,
    holes: list[CatalogSlotContent],
) -> AvailableTemplateResponse:
    return AvailableTemplateResponse(
        id=f"drive:{key}",
        preview_image_url=_preview(filename),
        min_sheets=1,
        max_sheets=1,
        orientation="LANDSCAPE",
        version="drive-15x28",
        style_tags=["traditional", "candid"],
        style_family="both",
        style_type=title,
        event_type="Wedding",
        sheet_size="15x28",
        resolution_dpi=300,
        bit_depth=16,
        color_mode="RGB",
        sheet_count=1,
        canvas_width=8400,
        canvas_height=4500,
        slots=holes,
    )


def drive_templates() -> list[AvailableTemplateResponse]:
    """Five real 15×28 landscape Drive sheets. Works for every event and look."""
    return [
        _sheet(
            "15x28-1-1",
            "15x28-1_1.png",
            "1 (1).psd",
            [_slot("S1", 2, 54, 46, 40, ["bride", "groom"], 2, "Bride and groom, lower left.")],
        ),
        _sheet(
            "15x28-1-5",
            "15x28-1_5.png",
            "1 (5).psd",
            [
                _slot("S1", 4, 28, 26, 18, ["bride", "groom"], 2, "Bride and groom, wide top.", "couple"),
                _slot("S2", 4, 48, 26, 18, ["bride_mother", "bride_father"], 2, "Bride's parents, wide middle.", "family"),
                _slot("S3", 4, 68, 26, 18, ["bride"], 1, "Bride, wide lower band.", "portrait"),
                _slot("S4", 56, 16, 22, 40, ["groom"], 1, "Groom, right page.", "portrait"),
            ],
        ),
        _sheet(
            "15x28-1-6",
            "15x28-1_6.png",
            "1 (6).psd",
            [
                _slot("S1", 0, 0, 48, 42, ["bride", "groom"], 2, "Bride and groom, top left."),
                _slot("S2", 52, 0, 48, 42, ["groom_father", "groom_mother"], 2, "Groom's parents, top right."),
                _slot("S3", 2, 50, 22, 22, ["bride"], 1, "Bride portrait, lower left."),
                _slot("S4", 26, 50, 22, 22, ["groom"], 1, "Groom portrait, lower middle."),
                _slot("S5", 2, 74, 22, 22, ["bride_mother"], 1, "Bride's mother, bottom left."),
                _slot("S6", 26, 74, 22, 22, ["bride_father"], 1, "Bride's father, bottom middle."),
                _slot("S7", 52, 50, 20, 46, ["bride", "groom"], 2, "Couple, tall center."),
                _slot("S8", 76, 50, 22, 22, ["groom_mother"], 1, "Groom's mother, right top."),
                _slot("S9", 76, 74, 22, 22, ["groom_father"], 1, "Groom's father, right bottom."),
            ],
        ),
        _sheet(
            "15x28-1-9",
            "15x28-1_9.png",
            "1 (9).psd",
            [
                _slot("S1", 4, 16, 22, 36, ["primary"], 2, "Left page, large block."),
                _slot("S2", 28, 16, 18, 16, ["family"], 1, "Left page, top right of the grid."),
                _slot("S3", 4, 54, 22, 28, ["family"], 2, "Left page, wide block."),
                _slot("S4", 28, 34, 18, 14, ["bride_sister"], 1, "Bride's sister, left stack top."),
                _slot("S5", 28, 50, 18, 14, ["groom_sister"], 1, "Groom's sister, left stack middle."),
                _slot("S6", 28, 66, 18, 16, ["relative"], 1, "Relative, left stack bottom."),
                *[
                    _slot(f"R{i+1}", 56, 2 + i * 12, 40, 10, ["guest"], 1, f"Right page strip {i+1}.")
                    for i in range(8)
                ],
            ],
        ),
        _sheet(
            "15x28-1-10",
            "15x28-1_10.png",
            "1 (10).psd",
            [
                _slot("S1", 0, 0, 52, 100, ["bride", "groom"], 2, "Bride and groom, full left page.", "couple"),
                _slot("S2", 56, 3, 40, 30, ["bride_mother", "bride_father"], 2, "Bride's parents, top right.", "family"),
                _slot("S3", 56, 35, 40, 30, ["bride"], 1, "Bride, middle right.", "portrait"),
                _slot("S4", 56, 67, 40, 30, ["groom"], 1, "Groom, lower right.", "portrait"),
            ],
        ),
    ]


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
