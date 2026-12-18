from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Float, JSON, DateTime, ARRAY, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from ..db.session import Base

# Alembic creates REAL[] when pgvector is unavailable. Using pgvector's Vector()
# type against REAL[] makes asyncpg receive a string and fail on write
# ("a sized iterable container expected (got type 'str')"). ARRAY(Float)
# matches the fallback schema and still works if columns are later migrated
# to vector.
def _embedding_col(dim: int, nullable: bool = True):
    return Column(ARRAY(Float), nullable=nullable)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    role = Column(String, default="DESIGNER")  # ADMIN, OWNER, DESIGNER, CLIENT
    full_name = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class EventType(Base):
    __tablename__ = "event_types"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True)
    slug = Column(String, unique=True)
    description = Column(String, nullable=True)
    default_role_pack_slug = Column(String, nullable=True)


class RolePack(Base):
    """Per-event relationship / role vocabulary (wedding, birthday, corporate, …)."""
    __tablename__ = "role_packs"
    id = Column(Integer, primary_key=True, index=True)
    slug = Column(String, unique=True, index=True)
    name = Column(String)
    description = Column(String, nullable=True)
    version = Column(String, default="1.0")
    is_system = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    roles = relationship("RolePackRole", back_populates="pack", cascade="all, delete-orphan")


class RolePackRole(Base):
    __tablename__ = "role_pack_roles"
    id = Column(Integer, primary_key=True, index=True)
    role_pack_id = Column(Integer, ForeignKey("role_packs.id", ondelete="CASCADE"), index=True)
    key = Column(String, index=True)  # e.g. groom, birthday_person
    label = Column(String)
    group_key = Column(String, nullable=True)  # couple, bride_family, …
    side = Column(String, nullable=True)  # bride | groom | None
    is_exclude_default = Column(Boolean, default=False)  # photographer etc.
    sort_order = Column(Integer, default=0)
    is_custom = Column(Boolean, default=False)
    album_id = Column(Integer, ForeignKey("albums.id"), nullable=True)  # custom roles scoped to album

    pack = relationship("RolePack", back_populates="roles")


class AlbumRolePack(Base):
    """Albums may attach one or more role packs (multi-day events)."""
    __tablename__ = "album_role_packs"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), index=True)
    role_pack_id = Column(Integer, ForeignKey("role_packs.id", ondelete="CASCADE"), index=True)
    is_primary = Column(Boolean, default=False)


class IdentityRegistration(Base):
    __tablename__ = "identity_registrations"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id"))
    label = Column(String)  # display name (may be PII-encrypted)
    role_key = Column(String, nullable=True, index=True)  # pack role key, e.g. groom
    role_pack_role_id = Column(Integer, ForeignKey("role_pack_roles.id"), nullable=True)
    group_key = Column(String, nullable=True)
    side = Column(String, nullable=True)
    related_to_id = Column(Integer, ForeignKey("identity_registrations.id"), nullable=True)
    crop_previews = Column(JSON, nullable=True)  # [{key, bbox, preview_url}]
    face_embeddings_avg = _embedding_col(512, nullable=True)
    sample_image_ids = Column(JSON)  # List of image/face IDs or sample keys
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    album = relationship("Album", back_populates="identity_registrations")
    related_to = relationship("IdentityRegistration", remote_side=[id])

class Album(Base):
    __tablename__ = "albums"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    event_type_id = Column(Integer, ForeignKey("event_types.id"))
    title = Column(String, default="Untitled Album")
    orientation = Column(String, default="LANDSCAPE")  # LANDSCAPE, PORTRAIT
    bit_depth = Column(Integer, default=16)  # 8, 16, 32
    sheet_count = Column(Integer)
    album_size = Column(String, nullable=True)  # e.g. "8x10", "12x12" (inches)
    style_family = Column(String, nullable=True)  # traditional | candid | both
    status = Column(String, default="CONFIGURING")  # CONFIGURING, CONFIGURING_TEMPLATE_SELECTED, READY_FOR_AUTO_FILL, AUTO_FILL_RUNNING, AUTO_FILLED, RENDER_RUNNING, READY, FAILED, QUEUED, PROCESSING
    template_id = Column(Integer, ForeignKey("templates.id"), nullable=True)
    template_set_id = Column(Integer, ForeignKey("template_sets.id"), nullable=True)
    style_family = Column(String, nullable=True)  # traditional | candid | traditional_candid
    background_config = Column(JSON, nullable=True)  # global + per-sheet overrides
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User", backref="albums")
    event_type = relationship("EventType", backref="albums")
    template = relationship("Template", backref="albums")
    sheets = relationship("Sheet", back_populates="album", order_by="Sheet.order")
    images = relationship("Image", back_populates="album")
    identity_registrations = relationship("IdentityRegistration", back_populates="album")
    render_jobs = relationship("RenderJob", back_populates="album")

class TemplateSet(Base):
    """One named collection of PSD spreads for a single event, look, orientation, and size."""

    __tablename__ = "template_sets"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    event_slug = Column(String, index=True, nullable=False)
    look = Column(String, index=True, nullable=False)
    orientation = Column(String, index=True, nullable=False)
    sheet_size = Column(String, index=True, nullable=False)
    categories = Column(JSON, nullable=True)  # event sub-categories, e.g. ["muhurtham", "couple"]
    visibility = Column(String, default="global", nullable=False, server_default="global", index=True)  # global (admin) | private (owner only)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    version = Column(Integer, default=1, nullable=False)
    status = Column(String, default="draft", index=True)  # draft | published | archived
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    published_at = Column(DateTime(timezone=True), nullable=True)

    files = relationship(
        "TemplateSetFile",
        back_populates="template_set",
        cascade="all, delete-orphan",
        order_by="TemplateSetFile.sort_order",
    )


class TemplateSetFile(Base):
    __tablename__ = "template_set_files"
    id = Column(Integer, primary_key=True, index=True)
    set_id = Column(Integer, ForeignKey("template_sets.id", ondelete="CASCADE"), index=True, nullable=False)
    filename = Column(String, nullable=False)
    sort_order = Column(Integer, default=0)
    status = Column(String, default="accepted")  # accepted | rejected
    problems = Column(JSON, nullable=True)
    psd_path = Column(Text, nullable=True)
    thumbnail_path = Column(Text, nullable=True)
    blueprint = Column(JSON, nullable=True)
    canvas_width = Column(Integer, nullable=True)
    canvas_height = Column(Integer, nullable=True)
    dpi = Column(Integer, nullable=True)
    slot_count = Column(Integer, default=0)

    template_set = relationship("TemplateSet", back_populates="files")


class Template(Base):
    __tablename__ = "templates"
    id = Column(Integer, primary_key=True, index=True)
    event_type_id = Column(Integer, ForeignKey("event_types.id"))
    orientation = Column(String)
    sheet_size = Column(String, nullable=True)  # e.g. "8x10", "12x12" (inches)
    min_sheets = Column(Integer)
    max_sheets = Column(Integer)
    preview_image_url = Column(String, nullable=True)
    template_json = Column(JSON)  # layout, frames, locked layers, guides
    version = Column(String, default="1.0")
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_public = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    event_type = relationship("EventType", backref="templates")
    sheets_def = relationship("TemplateSheet", back_populates="template", order_by="TemplateSheet.sheet_index")


class TemplateSheet(Base):
    __tablename__ = "template_sheets"
    id = Column(Integer, primary_key=True, index=True)
    template_id = Column(Integer, ForeignKey("templates.id"))
    sheet_index = Column(Integer)  # 1..N
    layout_json = Column(JSON)  # frames: [{ slot_id, x_pct, y_pct, w_pct, h_pct, z_index, ... }]

    template = relationship("Template", back_populates="sheets_def")

class Sheet(Base):
    __tablename__ = "sheets"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id"))
    order = Column(Integer)  # sheet_index 1..N
    layout_json = Column(JSON, nullable=True)  # frames, masks, instructions (copy from template_sheet)
    background_rgb = Column(String, nullable=True)  # per-sheet override
    
    album = relationship("Album", back_populates="sheets")
    slots = relationship("Slot", back_populates="sheet", order_by="Slot.z_index")

class Slot(Base):
    __tablename__ = "slots"
    id = Column(Integer, primary_key=True, index=True)
    sheet_id = Column(Integer, ForeignKey("sheets.id"))
    slot_id_in_layout = Column(String)  # from template frame slot_id
    # Geometry from template (percent 0-100)
    x_pct = Column(Float, default=0.0)
    y_pct = Column(Float, default=0.0)
    width_pct = Column(Float, default=100.0)
    height_pct = Column(Float, default=100.0)
    z_index = Column(Integer, default=0)
    instructions = Column(JSON, nullable=True)  # mask_points, etc.
    # Assignment
    image_id = Column(Integer, ForeignKey("images.id"), nullable=True)
    score = Column(Float, nullable=True)
    status = Column(String, default="EMPTY")  # EMPTY, AUTO_FILLED, MANUAL_OVERRIDE
    edit_params = Column(JSON, nullable=True)  # brightness, contrast, saturation, crop_rect, rotation (non-destructive)
    crop_data = Column(JSON, nullable=True)  # crop_region [x,y,w,h] normalized, scale, offset_x, offset_y, rotation
    rotation = Column(Float, default=0.0)
    filter_data = Column(JSON, nullable=True)
    freehand_path = Column(JSON, nullable=True)

    sheet = relationship("Sheet", back_populates="slots")
    image = relationship("Image")
    rule = relationship("SlotRule", back_populates="slot", uselist=False)

class SlotRule(Base):
    __tablename__ = "slot_rules"
    id = Column(Integer, primary_key=True, index=True)
    template_sheet_id = Column(Integer, nullable=True)  # optional link to template definition
    slot_id = Column(Integer, ForeignKey("slots.id"))
    logic_json = Column(JSON, nullable=True)  # Expression tree AND/OR/NOT with identity refs
    must_include = Column(ARRAY(Integer), nullable=True)  # IdentityRegistration IDs
    must_not_include = Column(ARRAY(Integer), nullable=True)
    # Role keys from ATU slot_brief — resolved to identity IDs at match / sync time
    must_include_roles = Column(JSON, nullable=True)  # ["groom", "bride"]
    must_exclude_roles = Column(JSON, nullable=True)  # ["photographer"]
    scene_type = Column(String, nullable=True)
    chapter = Column(String, nullable=True)
    min_faces = Column(Integer, default=0)
    max_faces = Column(Integer, nullable=True)
    min_quality_score = Column(Float, default=0.0)
    priority = Column(Integer, default=0)
    pose_type = Column(String, nullable=True)  # full_body | half_body | close_up (optional constraint)
    required_objects = Column(JSON, nullable=True)  # ["cake", "stage"] (optional; at least one present)

    slot = relationship("Slot", back_populates="rule")

class Image(Base):
    __tablename__ = "images"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id"))
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    storage_path = Column(String)  # raw-uploads/ or S3 key
    preview_url = Column(String, nullable=True)  # previews/
    filename = Column(String, nullable=True)
    exif = Column(JSON, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    # Intelligence
    aspect_ratio = Column(Float, nullable=True)
    resolution = Column(JSON, nullable=True)
    technical_metadata = Column(JSON, nullable=True)
    scene_embedding = _embedding_col(1280, nullable=True)  # OpenCLIP ViT-H/14
    quality_score = Column(Float, default=0.0)
    status = Column(String, default="UPLOADED")  # UPLOADED, ANALYZED, ERROR
    cull_status = Column(String, nullable=True)  # active, culled (set by culling service)
    cluster_id = Column(Integer, nullable=True)
    edit_params = Column(JSON, nullable=True)  # non-destructive photo editor

    album = relationship("Album", back_populates="images")
    faces = relationship("Face", back_populates="image")
    objects = relationship("DetectedObject", back_populates="image")

class RenderJob(Base):
    __tablename__ = "render_jobs"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id"))
    status = Column(String, default="QUEUED")  # QUEUED, RUNNING, COMPLETED, FAILED
    error_message = Column(Text, nullable=True)
    output_pdf_url = Column(String, nullable=True)
    output_tiff_urls = Column(JSON, nullable=True)  # list of S3 URLs
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    album = relationship("Album", back_populates="render_jobs")

class Face(Base):
    __tablename__ = "faces"
    id = Column(Integer, primary_key=True, index=True)
    image_id = Column(Integer, ForeignKey("images.id"))
    bounding_box = Column(JSON)
    embedding = _embedding_col(512, nullable=True)  # ArcFace
    smile_score = Column(Float, nullable=True)
    eye_open_score = Column(Float, nullable=True)  # 0=closed, 1=open (FaceMesh EAR)
    landmarks = Column(JSON, nullable=True)
    pose = Column(JSON, nullable=True)
    identity_id = Column(Integer, ForeignKey("identity_registrations.id"), nullable=True)
    confidence = Column(Float, nullable=True)

    image = relationship("Image", back_populates="faces")

class DetectedObject(Base):
    __tablename__ = "objects"
    id = Column(Integer, primary_key=True, index=True)
    image_id = Column(Integer, ForeignKey("images.id"))
    label = Column(String)
    confidence = Column(Float)
    bounding_box = Column(JSON)
    
    image = relationship("Image", back_populates="objects")


class FootageClip(Base):
    __tablename__ = "footage_clips"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), index=True)
    filename = Column(String, nullable=False)
    storage_path = Column(String, nullable=False)
    content_type = Column(String, nullable=True)
    duration_sec = Column(Float, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SongTrack(Base):
    __tablename__ = "song_tracks"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), index=True)
    filename = Column(String, nullable=False)
    storage_path = Column(String, nullable=False)
    content_type = Column(String, nullable=True)
    duration_sec = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class FilmEdit(Base):
    __tablename__ = "film_edits"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), unique=True, index=True)
    timeline_json = Column(JSON, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class FilmRenderJob(Base):
    __tablename__ = "film_render_jobs"
    id = Column(Integer, primary_key=True, index=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), index=True)
    status = Column(String, default="QUEUED")
    progress = Column(Float, default=0)
    error_message = Column(Text, nullable=True)
    output_path = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)


class MultipartUpload(Base):
    __tablename__ = "multipart_uploads"
    id = Column(String, primary_key=True)
    album_id = Column(Integer, ForeignKey("albums.id", ondelete="CASCADE"), index=True)
    object_key = Column(String, nullable=False)
    content_type = Column(String, nullable=True)
    kind = Column(String, nullable=False)  # photo | footage | song
    part_size = Column(Integer, nullable=False)
    size_bytes = Column(Integer, nullable=True)
    part_count = Column(Integer, nullable=False)
    status = Column(String, default="OPEN")
    s3_upload_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# Secure test hosting: sign-in sessions, activity log and security alerts.
# ---------------------------------------------------------------------------
class AuthSession(Base):
    """One signed-in browser session. A new sign-in ends the older ones."""
    __tablename__ = "auth_sessions"
    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    email = Column(String, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_reason = Column(String, nullable=True)
    fingerprint_hash = Column(String(128), nullable=True)
    ua_hash = Column(String(128), nullable=True)
    ip = Column(String, nullable=True)
    user_agent = Column(Text, nullable=True)
    browser = Column(String, nullable=True)
    os = Column(String, nullable=True)
    device_type = Column(String, nullable=True)
    screen = Column(String, nullable=True)
    timezone = Column(String, nullable=True)
    language = Column(String, nullable=True)
    country = Column(String, nullable=True)
    city = Column(String, nullable=True)
    network_flag = Column(String, nullable=True)  # tor | unknown


class AuditEvent(Base):
    """Activity log row: sign-ins, page views, actions, visits and blocked requests."""
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    category = Column(String, index=True)  # auth | page | action | client | visit | bot | security
    event = Column(String, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    email = Column(String, nullable=True, index=True)
    session_id = Column(String(64), nullable=True, index=True)
    path = Column(Text, nullable=True)
    method = Column(String, nullable=True)
    status_code = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    ip = Column(String, nullable=True)
    user_agent = Column(Text, nullable=True)
    browser = Column(String, nullable=True)
    os = Column(String, nullable=True)
    device_type = Column(String, nullable=True)
    screen = Column(String, nullable=True)
    timezone = Column(String, nullable=True)
    language = Column(String, nullable=True)
    referrer = Column(Text, nullable=True)
    country = Column(String, nullable=True)
    city = Column(String, nullable=True)
    network_flag = Column(String, nullable=True)
    detail = Column(JSON, nullable=True)


class SecurityAlert(Base):
    """Alerts for the owner: new device, new location, failed-sign-in burst, bot attempts."""
    __tablename__ = "security_alerts"
    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    kind = Column(String, index=True)
    severity = Column(String, default="warning")
    email = Column(String, nullable=True, index=True)
    ip = Column(String, nullable=True)
    message = Column(Text)
    detail = Column(JSON, nullable=True)
    notified = Column(String, nullable=True)  # sent | not-configured | failed: ...
