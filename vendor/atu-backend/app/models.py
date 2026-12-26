import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    event_type: Mapped[str] = mapped_column(String(120), index=True)
    orientation: Mapped[str] = mapped_column(String(64), index=True)
    sheet_size: Mapped[str] = mapped_column(String(64), index=True)
    style_type: Mapped[str] = mapped_column(String(180), index=True)
    # Gambit catalog filters (after event): Traditional|Candid → size → dpi → bit.
    style_family: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    resolution_dpi: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    color_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bit_depth: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    folder_path: Mapped[str] = mapped_column(Text)
    preview_url: Mapped[str] = mapped_column(Text)
    blueprint_path: Mapped[str] = mapped_column(Text)
    canvas_width: Mapped[int] = mapped_column(Integer)
    canvas_height: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    slots: Mapped[list["TemplateSlot"]] = relationship(
        "TemplateSlot",
        back_populates="template",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class TemplateSlot(Base):
    __tablename__ = "template_slots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    template_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("templates.id", ondelete="CASCADE"),
        index=True,
    )
    slot_name: Mapped[str] = mapped_column(String(160))
    x: Mapped[int] = mapped_column(Integer)
    y: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    mask_type: Mapped[str] = mapped_column(String(32))
    mask_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    vector_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    transform_matrix: Mapped[list | None] = mapped_column(JSON, nullable=True)
    z_index: Mapped[int] = mapped_column(Integer, default=0)
    blend_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)

    template: Mapped[Template] = relationship("Template", back_populates="slots")
