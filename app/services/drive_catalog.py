"""The real 15×28 Drive PSD pack.

These five sheets are the only print templates that exist until the
50-per-category library is on the ATU catalog. Generated sizes such as
12×30 and 12×36 are not part of this pack and are not returned.

Each hole is a percentage of the landscape spread, read from the PSD preview.
"""
from __future__ import annotations

from ..core.config import settings
from ..schemas.album import AvailableTemplateResponse, CatalogSlotContent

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


def _slot(slot_id: str, x: float, y: float, w: float, h: float, roles: list[str], faces: int, text: str) -> CatalogSlotContent:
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
        scene_type="portrait" if faces <= 2 else "group",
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
        event_type=None,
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
            [_slot("S1", 2, 54, 46, 40, ["primary"], 1, "Single hero hole, lower left of the spread.")],
        ),
        _sheet(
            "15x28-1-5",
            "15x28-1_5.png",
            "1 (5).psd",
            [
                _slot("S1", 4, 28, 26, 18, ["primary"], 1, "Left stack, top."),
                _slot("S2", 4, 48, 26, 18, ["primary"], 1, "Left stack, middle."),
                _slot("S3", 4, 68, 26, 18, ["family"], 2, "Left stack, bottom."),
                _slot("S4", 56, 16, 22, 40, ["primary"], 2, "Right page portrait."),
            ],
        ),
        _sheet(
            "15x28-1-6",
            "15x28-1_6.png",
            "1 (6).psd",
            [
                _slot("S1", 0, 0, 48, 42, ["primary"], 2, "Top band, left page."),
                _slot("S2", 52, 0, 48, 42, ["primary"], 2, "Top band, right page."),
                _slot("S3", 2, 50, 22, 22, ["family"], 1, "Lower left grid."),
                _slot("S4", 26, 50, 22, 22, ["family"], 1, "Lower left grid."),
                _slot("S5", 2, 74, 22, 22, ["family"], 1, "Lower left grid."),
                _slot("S6", 26, 74, 22, 22, ["family"], 1, "Lower left grid."),
                _slot("S7", 52, 50, 20, 46, ["primary"], 1, "Tall center hole."),
                _slot("S8", 76, 50, 22, 22, ["family"], 1, "Right stack, top."),
                _slot("S9", 76, 74, 22, 22, ["family"], 1, "Right stack, bottom."),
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
                _slot("S4", 28, 34, 18, 14, ["family"], 1, "Left page stack."),
                _slot("S5", 28, 50, 18, 14, ["family"], 1, "Left page stack."),
                _slot("S6", 28, 66, 18, 16, ["family"], 1, "Left page stack."),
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
                _slot("S1", 0, 0, 46, 100, ["primary"], 2, "Left page, full bleed."),
                _slot("S2", 52, 16, 32, 20, ["family"], 2, "Right stack, top."),
                _slot("S3", 52, 38, 32, 20, ["family"], 2, "Right stack, middle."),
                _slot("S4", 52, 60, 32, 22, ["family"], 2, "Right stack, bottom."),
            ],
        ),
    ]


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
    # The pack is tagged both, so Traditional, Candid, and combined all use it.
    _ = look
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
