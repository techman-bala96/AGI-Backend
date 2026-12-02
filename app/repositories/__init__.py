"""Persistence ports and SQLAlchemy adapters (dependency inversion)."""

from .album_repository import AlbumRepository, SqlAlchemyAlbumRepository
from .event_type_repository import EventTypeRepository, SqlAlchemyEventTypeRepository
from .export_repository import ExportRepository, SqlAlchemyExportRepository, SqlAlchemyRenderJobFailureRepository
from .identity_repository import IdentityRegistrationRepository, SqlAlchemyIdentityRegistrationRepository
from .image_repository import ImageRepository, SqlAlchemyImageRepository
from .render_job_repository import RenderJobRepository, SqlAlchemyRenderJobRepository
from .role_pack_repository import RolePackRepository, SqlAlchemyRolePackRepository
from .sheet_slot_repository import SheetSlotRepository, SqlAlchemySheetSlotRepository
from .slot_matching_repository import SlotMatchingRepository, SqlAlchemySlotMatchingRepository
from .slot_rule_repository import SlotRuleRepository, SqlAlchemySlotRuleRepository
from .template_layout_repository import TemplateLayoutRepository, SqlAlchemyTemplateLayoutRepository
from .user_repository import UserRepository, SqlAlchemyUserRepository

__all__ = [
    "AlbumRepository",
    "SqlAlchemyAlbumRepository",
    "EventTypeRepository",
    "SqlAlchemyEventTypeRepository",
    "ExportRepository",
    "SqlAlchemyExportRepository",
    "SqlAlchemyRenderJobFailureRepository",
    "IdentityRegistrationRepository",
    "SqlAlchemyIdentityRegistrationRepository",
    "ImageRepository",
    "SqlAlchemyImageRepository",
    "RenderJobRepository",
    "SqlAlchemyRenderJobRepository",
    "RolePackRepository",
    "SqlAlchemyRolePackRepository",
    "SheetSlotRepository",
    "SqlAlchemySheetSlotRepository",
    "SlotMatchingRepository",
    "SqlAlchemySlotMatchingRepository",
    "SlotRuleRepository",
    "SqlAlchemySlotRuleRepository",
    "TemplateLayoutRepository",
    "SqlAlchemyTemplateLayoutRepository",
    "UserRepository",
    "SqlAlchemyUserRepository",
]
