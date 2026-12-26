from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SlotBBox(BaseModel):
    x: int
    y: int
    w: int
    h: int


class SlotBBoxNormalized(BaseModel):
    x: float
    y: float
    w: float
    h: float


class SlotBrief(BaseModel):
    """Structured per-slot briefing extracted from PSD layer names / instruction layers.

    Consumed by AGI for matching (roles, counts, scene) while `instruction_text`
    remains the human-readable briefing string.

    Shape-frame detections (Rectangle N, …) set `needs_briefing=True` and leave
    role/scene fields empty — never invent who/what from geometry alone.
    """

    scene_type: str | None = None
    chapter: str | None = None
    must_include_roles: list[str] = Field(default_factory=list)
    must_exclude_roles: list[str] = Field(default_factory=list)
    min_faces: int | None = None
    max_faces: int | None = None
    pose_type: str | None = None
    required_objects: list[str] = Field(default_factory=list)
    free_text: str | None = None
    raw_layer_name: str | None = None
    source: str | None = None
    sheet_index: int | None = None
    sheet_kind: str | None = None
    needs_briefing: bool | None = None
    requirement: str | None = None  # required | optional
    shot_type: str | None = None  # portrait | candid | ritual | detail
    label: str | None = None
    roles_allowed: list[str] = Field(default_factory=list)


class BlueprintSlot(BaseModel):
    slot_name: str
    bbox: SlotBBox
    bbox_norm: SlotBBoxNormalized | None = None
    instruction_text: str | None = None
    slot_brief: SlotBrief | None = None
    mask_type: str
    vector_path: list[Any] | None = None
    mask_path: str | None = None
    transform_matrix: list[float] | None = None
    z_index: int = 0
    blend_mode: str | None = None
    overlaps_with: list[str] = Field(default_factory=list)
    # Parsed "placing | rule | edit" info from the slot layer name (None when the name has none).
    layer_info: dict[str, Any] | None = None


class BlueprintCanvas(BaseModel):
    width: int
    height: int


class BlueprintSheet(BaseModel):
    """One physical/design sheet inside a multi-sheet Indian album template."""

    sheet_index: int
    sheet_kind: str  # cover | flyleaf | transparent | chapter | spread | specialty | closing
    title: str
    specialty: str | None = None  # flyleaf | transparent | acetate | die_cut | gatefold | None
    chapter: str | None = None
    slots: list[BlueprintSlot] = Field(default_factory=list)


class BlueprintData(BaseModel):
    template_id: str
    event_type: str
    orientation: str
    sheet_size: str
    style_type: str
    canvas: BlueprintCanvas
    slots: list[BlueprintSlot]
    sheets: list[BlueprintSheet] = Field(default_factory=list)
    instruction_convention_version: str = "atu-slot-brief-v1"
    library_key: str | None = None
    sheet_count: int | None = None
    # Catalog filters after event type: Traditional|Candid → size → dpi → bit depth.
    style_family: str | None = None  # traditional | candid | traditional_candid
    resolution_dpi: int | None = None
    color_mode: str | None = None  # RGB | CMYK | …
    bit_depth: int | None = None  # 8 | 16


class LayoutText(BaseModel):
    """Title or folio placeholder on the blank spread (not a photo window)."""
    kind: str  # title | folio
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    text: str = ""
    sub: str = ""
    align: str = "center"


class TemplateOut(BaseModel):
    id: str
    event_type: str
    orientation: str
    sheet_size: str
    style_type: str
    folder_path: str
    preview_url: str
    blueprint_path: str
    canvas_width: int
    canvas_height: int
    created_at: datetime
    style_family: str | None = None
    resolution_dpi: int | None = None
    color_mode: str | None = None
    bit_depth: int | None = None
    # Window geometry for a blank layout preview (no sample photographs).
    slots: list[BlueprintSlot] = Field(default_factory=list)
    texts: list[LayoutText] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class TemplateDetail(TemplateOut):
    slots: list[BlueprintSlot] = Field(default_factory=list)
    sheets: list[BlueprintSheet] = Field(default_factory=list)
    sheet_count: int | None = None
    library_key: str | None = None
