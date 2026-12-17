"""Request and response shapes for template sets."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TemplateFileReport(BaseModel):
    id: int | None = None
    filename: str
    status: str
    problems: list[str] = Field(default_factory=list)
    thumbnail_url: str | None = None
    slot_count: int = 0
    canvas_width: int | None = None
    canvas_height: int | None = None
    dpi: int | None = None
    sort_order: int = 0


class TemplateSetResponse(BaseModel):
    id: int
    name: str
    version: int
    status: str
    event: str
    look: str
    orientation: str
    size: str
    categories: list[str] = Field(default_factory=list)
    visibility: str = "global"
    owner_user_id: int | None = None
    created_by: int | None = None
    created_at: datetime | None = None
    published_at: datetime | None = None
    files: list[TemplateFileReport] = Field(default_factory=list)
    source: str = "admin"


class TemplateSetTagsUpdate(BaseModel):
    event: str
    categories: list[str] = Field(default_factory=list)


class TemplateSetCreateResult(TemplateSetResponse):
    accepted: int = 0
    rejected: int = 0


def file_report(row, *, thumbnail_url: str | None = None) -> TemplateFileReport:
    return TemplateFileReport(
        id=getattr(row, "id", None),
        filename=row.filename,
        status=row.status or "rejected",
        problems=list(row.problems or []),
        thumbnail_url=thumbnail_url,
        slot_count=int(row.slot_count or 0),
        canvas_width=row.canvas_width,
        canvas_height=row.canvas_height,
        dpi=row.dpi,
        sort_order=int(row.sort_order or 0),
    )


def set_response(row, *, file_urls: dict[int, str] | None = None) -> TemplateSetResponse:
    urls = file_urls or {}
    files = []
    for item in list(row.files or []):
        files.append(file_report(item, thumbnail_url=urls.get(item.id)))
    return TemplateSetResponse(
        id=row.id,
        name=row.name,
        version=int(row.version or 1),
        status=row.status,
        event=row.event_slug,
        look=row.look,
        orientation=row.orientation,
        size=row.sheet_size,
        categories=list(getattr(row, "categories", None) or []),
        visibility=getattr(row, "visibility", None) or "global",
        owner_user_id=getattr(row, "owner_user_id", None),
        created_by=row.created_by,
        created_at=row.created_at,
        published_at=row.published_at,
        files=files,
    )


class FilledSlotCheck(BaseModel):
    slot_id: str
    image_id: str | None = None
    requirement: str | None = None
    required_objects: list[str] = Field(default_factory=list)
    detected_labels: list[str] = Field(default_factory=list)
    face_boxes: list[dict[str, Any]] = Field(default_factory=list)
    crop: dict[str, Any] | None = None
    whole_object: bool = False
    object_box: dict[str, Any] | None = None
