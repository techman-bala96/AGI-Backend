from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class RolePackRoleResponse(BaseModel):
    id: int
    key: str
    label: str
    group_key: Optional[str] = None
    side: Optional[str] = None
    is_exclude_default: bool = False
    sort_order: int = 0
    is_custom: bool = False
    album_id: Optional[int] = None

    class Config:
        from_attributes = True


class RolePackResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    version: Optional[str] = "1.0"
    is_system: bool = True
    created_at: Optional[datetime] = None
    roles: list[RolePackRoleResponse] = Field(default_factory=list)

    class Config:
        from_attributes = True


class CustomRoleCreate(BaseModel):
    key: str
    label: str
    group_key: Optional[str] = None
    side: Optional[str] = None
    album_id: Optional[int] = None


class AlbumRolePacksUpdate(BaseModel):
    pack_slugs: list[str]
    primary_slug: Optional[str] = None


class SlotBriefingItem(BaseModel):
    sheet_id: int
    sheet_order: int
    slot_id: int
    slot_name: str
    instruction_text: Optional[str] = None
    scene_type: Optional[str] = None
    chapter: Optional[str] = None
    must_include_roles: list[str] = Field(default_factory=list)
    must_exclude_roles: list[str] = Field(default_factory=list)
    min_faces: Optional[int] = None
    max_faces: Optional[int] = None
    pose_type: Optional[str] = None
    required_objects: list[str] = Field(default_factory=list)
    resolved_must_include_identity_ids: list[int] = Field(default_factory=list)
    resolved_must_exclude_identity_ids: list[int] = Field(default_factory=list)
    brief: Optional[dict] = None
    status: Optional[str] = None
    image_id: Optional[int] = None
