from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime

# ----- User -----
class UserBase(BaseModel):
    email: str
    full_name: Optional[str] = None
    role: str = "DESIGNER"

class UserCreate(UserBase):
    password: str

class UserResponse(UserBase):
    id: int
    is_active: bool
    created_at: Optional[datetime] = None
    class Config:
        from_attributes = True

# ----- EventType -----
class EventTypeBase(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    default_role_pack_slug: Optional[str] = None

class EventTypeCreate(EventTypeBase):
    pass

class EventTypeResponse(EventTypeBase):
    id: int
    class Config:
        from_attributes = True

# ----- Album -----
class AlbumBase(BaseModel):
    title: str = "Untitled Album"
    event_type_id: int
    orientation: str = "LANDSCAPE"  # LANDSCAPE | PORTRAIT
    bit_depth: int = 16  # 8 | 16 | 32
    sheet_count: int
    album_size: Optional[str] = None  # e.g. "8x10", "12x12" (inches)
    style_family: Optional[str] = None  # traditional | candid | traditional_candid

class AlbumCreate(AlbumBase):
    pass

class AlbumUpdate(BaseModel):
    title: Optional[str] = None
    sheet_count: Optional[int] = None
    album_size: Optional[str] = None
    orientation: Optional[str] = None
    bit_depth: Optional[int] = None
    event_type_id: Optional[int] = None
    style_family: Optional[str] = None  # traditional | candid | traditional_candid | both
    template_set_id: Optional[int] = None
    background_config: Optional[Dict[str, Any]] = None
    status: Optional[str] = None

class AlbumResponse(AlbumBase):
    id: int
    user_id: Optional[int] = None
    status: str
    template_id: Optional[int] = None
    template_set_id: Optional[int] = None
    style_family: Optional[str] = None
    background_config: Optional[Dict] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    class Config:
        from_attributes = True

# ----- Background config -----
class BackgroundConfigUpdate(BaseModel):
    global_default_rgb: Optional[str] = None
    global_default_hex: Optional[str] = None
    per_sheet_overrides: Optional[Dict[int, Dict[str, Any]]] = None  # sheet_index -> { rgb, hex, image_url }

# ----- Template -----
class TemplateBase(BaseModel):
    event_type_id: int
    orientation: str
    sheet_size: Optional[str] = None  # e.g. "8x10", "12x12"
    min_sheets: int = 1
    max_sheets: int = 999
    preview_image_url: Optional[str] = None
    template_json: Dict[str, Any]
    version: str = "1.0"
    is_public: bool = True

class TemplateCreate(TemplateBase):
    pass

class TemplateResponse(TemplateBase):
    id: int
    owner_id: Optional[int] = None
    created_at: Optional[datetime] = None
    class Config:
        from_attributes = True

class TemplateSheetResponse(BaseModel):
    id: int
    template_id: int
    sheet_index: int
    layout_json: Optional[Dict] = None
    class Config:
        from_attributes = True

# ----- Available templates (for selection) -----
class CatalogSlotContent(BaseModel):
    """Per-slot content and blank-layout window geometry from the template catalog."""
    slot_id: str
    x_pct: float = 0
    y_pct: float = 0
    width_pct: float = 0
    height_pct: float = 0
    z_index: int = 0
    instruction_text: Optional[str] = None
    sheet_index: Optional[int] = None
    sheet_kind: Optional[str] = None
    must_include_roles: List[str] = []
    must_exclude_roles: List[str] = []
    min_faces: Optional[int] = None
    max_faces: Optional[int] = None
    scene_type: Optional[str] = None
    chapter: Optional[str] = None
    pose_type: Optional[str] = None
    required_objects: List[str] = []
    requirement: Optional[str] = None
    shot_type: Optional[str] = None
    label: Optional[str] = None
    # Visible outline of the photo area, slot-normalised: {"kind": ..., "points": [[u, v], ...]}.
    mask: Optional[Dict] = None
    # Sample photo shown in this area of the sample preview: {"photo", "crop", "people", "full_body"}.
    sample: Optional[Dict] = None


# Older name used when passing blank-layout windows through available-templates.
CatalogSlotResponse = CatalogSlotContent


class LayoutTextResponse(BaseModel):
    kind: str
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    text: str = ""
    sub: str = ""
    align: str = "center"


class AvailableTemplateResponse(BaseModel):
    id: str
    # Display name, e.g. "Wedding 15×28 · Sheet 1".
    title: Optional[str] = None
    preview_image_url: Optional[str] = None
    min_sheets: int
    max_sheets: int
    orientation: str
    version: str
    style_tags: Optional[List[str]] = None
    # Gambit catalog fields (Traditional/Candid funnel)
    style_family: Optional[str] = None  # traditional | candid | traditional_candid | both
    style_type: Optional[str] = None
    event_type: Optional[str] = None
    sheet_size: Optional[str] = None
    resolution_dpi: Optional[int] = None
    bit_depth: Optional[int] = None
    color_mode: Optional[str] = None
    sheet_count: Optional[int] = None
    canvas_width: Optional[int] = None
    canvas_height: Optional[int] = None
    # Blank layout: window geometry and title/folio placeholders. Sample photos are not part of the template.
    slots: List[CatalogSlotContent] = []
    texts: Optional[List[LayoutTextResponse]] = None
    # The PSD's own artwork (background, text, decorations, empty photo areas).
    design_image_url: Optional[str] = None
    # The same design filled with real wedding sample photos (face and body safe crops).
    sample_preview_url: Optional[str] = None
    # PSD text and ornaments drawn above the photos (transparent PNG), when the sheet has any.
    overlay_image_url: Optional[str] = None

class SelectTemplateRequest(BaseModel):
    template_id: str

# ----- Sheet & Slot -----
class SlotBase(BaseModel):
    slot_id_in_layout: str
    x_pct: float = 0.0
    y_pct: float = 0.0
    width_pct: float = 100.0
    height_pct: float = 100.0
    z_index: int = 0
    instructions: Optional[Dict] = None

class SlotResponse(SlotBase):
    id: int
    sheet_id: int
    image_id: Optional[int] = None
    score: Optional[float] = None
    status: str
    edit_params: Optional[Dict] = None
    crop_data: Optional[Dict] = None
    rotation: float = 0.0
    filter_data: Optional[Dict] = None
    freehand_path: Optional[List] = None
    preview_url: Optional[str] = None  # Presigned URL for slot image preview (lazy)
    class Config:
        from_attributes = True

class SlotAssignmentUpdate(BaseModel):
    image_id: Optional[int] = None
    edit_params: Optional[Dict] = None
    crop_data: Optional[Dict] = None
    rotation: Optional[float] = None
    filter_data: Optional[Dict] = None
    swap: bool = False

class SheetResponse(BaseModel):
    id: int
    album_id: int
    order: int
    layout_json: Optional[Dict] = None
    background_rgb: Optional[str] = None
    slots: List[SlotResponse] = []
    class Config:
        from_attributes = True

# ----- SlotRule -----
class SlotRuleBase(BaseModel):
    logic_json: Optional[Dict] = None
    must_include: Optional[List[int]] = None
    must_not_include: Optional[List[int]] = None
    must_include_roles: Optional[List[str]] = None
    must_exclude_roles: Optional[List[str]] = None
    scene_type: Optional[str] = None
    chapter: Optional[str] = None
    min_faces: int = 0
    max_faces: Optional[int] = None
    min_quality_score: float = 0.0
    priority: int = 0
    pose_type: Optional[str] = None  # full_body | half_body | close_up
    required_objects: Optional[List[str]] = None  # ["cake", "stage"]

class SlotRuleCreate(SlotRuleBase):
    slot_id: int

class SlotRuleUpdate(BaseModel):
    logic_json: Optional[Dict] = None
    must_include: Optional[List[int]] = None
    must_not_include: Optional[List[int]] = None
    must_include_roles: Optional[List[str]] = None
    must_exclude_roles: Optional[List[str]] = None
    scene_type: Optional[str] = None
    chapter: Optional[str] = None
    min_faces: Optional[int] = None
    max_faces: Optional[int] = None
    min_quality_score: Optional[float] = None
    priority: Optional[int] = None
    pose_type: Optional[str] = None
    required_objects: Optional[List[str]] = None

class SlotRuleResponse(SlotRuleBase):
    id: int
    slot_id: int
    template_sheet_id: Optional[int] = None
    class Config:
        from_attributes = True

# ----- Image -----
class ImageMetadataCreate(BaseModel):
    filename: str
    s3_key: str
    width: Optional[int] = None
    height: Optional[int] = None
    exif: Optional[Dict] = None

class ImageEditUpdate(BaseModel):
    edit_params: Optional[Dict[str, Any]] = None

class ImageResponse(BaseModel):
    id: int
    album_id: int
    storage_path: str
    preview_url: Optional[str] = None
    filename: Optional[str] = None
    status: str
    quality_score: float = 0.0
    width: Optional[int] = None
    height: Optional[int] = None
    cull_status: Optional[str] = None
    technical_metadata: Optional[dict] = None
    class Config:
        from_attributes = True

# ----- IdentityRegistration -----
class IdentityRegistrationBase(BaseModel):
    label: str
    role_key: Optional[str] = None
    role_pack_role_id: Optional[int] = None
    group_key: Optional[str] = None
    side: Optional[str] = None
    related_to_id: Optional[int] = None

class IdentityRegistrationCreate(IdentityRegistrationBase):
    sample_face_ids: List[int] = []  # Face IDs to compute centroid from

class IdentityRegistrationUpdate(BaseModel):
    label: Optional[str] = None
    role_key: Optional[str] = None
    role_pack_role_id: Optional[int] = None
    group_key: Optional[str] = None
    side: Optional[str] = None
    related_to_id: Optional[int] = None
    crop_previews: Optional[List[Dict[str, Any]]] = None

class IdentityRegistrationResponse(IdentityRegistrationBase):
    id: int
    album_id: int
    sample_image_ids: Optional[List] = None
    crop_previews: Optional[List[Dict[str, Any]]] = None
    has_centroid: Optional[bool] = None
    class Config:
        from_attributes = True

# ----- Render -----
class RenderJobResponse(BaseModel):
    id: int
    album_id: int
    status: str
    error_message: Optional[str] = None
    output_pdf_url: Optional[str] = None
    output_tiff_urls: Optional[List[str]] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    class Config:
        from_attributes = True

# ----- Presigned URL -----
class PresignedUploadResponse(BaseModel):
    upload_url: str
    s3_key: str
    expires_in: int

# ----- Dashboard -----
class DashboardAlbumSummary(BaseModel):
    id: int
    title: str
    status: str
    event_type_id: int
    sheet_count: int
    created_at: Optional[datetime] = None
    progress_message: Optional[str] = None
    render_job_id: Optional[int] = None
    output_pdf_url: Optional[str] = None
