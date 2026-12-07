"""FastAPI dependencies: RBAC + repository/service wiring (DIP)."""
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.access import assert_role
from ..core.security import decode_access_token
from ..db.session import get_db
from ..models.models import User
from ..repositories.album_repository import SqlAlchemyAlbumRepository
from ..repositories.event_type_repository import SqlAlchemyEventTypeRepository
from ..repositories.export_repository import SqlAlchemyExportRepository
from ..repositories.identity_repository import SqlAlchemyIdentityRegistrationRepository
from ..repositories.image_repository import SqlAlchemyImageRepository
from ..repositories.render_job_repository import SqlAlchemyRenderJobRepository
from ..repositories.sheet_slot_repository import SqlAlchemySheetSlotRepository
from ..repositories.role_pack_repository import SqlAlchemyRolePackRepository
from ..repositories.slot_rule_repository import SqlAlchemySlotRuleRepository
from ..repositories.template_layout_repository import SqlAlchemyTemplateLayoutRepository
from ..repositories.template_set_repository import SqlAlchemyTemplateSetRepository
from ..repositories.user_repository import SqlAlchemyUserRepository
from ..services.album_crud_service import AlbumCrudService
from ..services.album_workflow_service import AlbumWorkflowService
from ..services.auth_service import AuthService
from ..services.event_type_service import EventTypeService
from ..services.image_album_service import ImageAlbumService
from ..services.role_pack_service import RolePackService
from ..services.slot_assignment_service import SlotAssignmentService
from ..services.slot_rule_service import SlotRuleService
from ..services.template_catalog_service import TemplateCatalogService
from ..services.template_set_service import TemplateSetService

http_bearer = HTTPBearer(auto_error=False)


def get_user_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyUserRepository:
    return SqlAlchemyUserRepository(db)


async def get_current_user_optional(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(http_bearer),
) -> User | None:
    """Bearer token or session cookie; session, allowlist and device checks live in services.sessions."""
    from ..services.sessions import resolve

    user, _sess, _reason = await resolve(request)
    return user


async def get_current_user(
    user: User | None = Depends(get_current_user_optional),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_roles(*allowed_roles: str):
    async def _require(user: User = Depends(get_current_user)) -> User:
        return assert_role(user, *allowed_roles)

    return _require


RequireOwner = Annotated[User, Depends(require_roles("OWNER"))]
RequireAdmin = Annotated[User, Depends(require_roles("ADMIN"))]
async def _require_activity_admin(user: User = Depends(get_current_user)) -> User:
    from ..core.hosting import is_activity_admin

    if not is_activity_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access restricted")
    return user


RequireActivityAdmin = Annotated[User, Depends(_require_activity_admin)]
RequireOwnerOrDesigner = Annotated[User, Depends(require_roles("OWNER", "DESIGNER"))]
CurrentUserOptional = Annotated[User | None, Depends(get_current_user_optional)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def get_auth_service(
    users: SqlAlchemyUserRepository = Depends(get_user_repository),
) -> AuthService:
    return AuthService(users)


def get_album_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyAlbumRepository:
    return SqlAlchemyAlbumRepository(db)


def get_event_type_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyEventTypeRepository:
    return SqlAlchemyEventTypeRepository(db)


def get_image_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyImageRepository:
    return SqlAlchemyImageRepository(db)


def get_identity_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyIdentityRegistrationRepository:
    return SqlAlchemyIdentityRegistrationRepository(db)


def get_render_job_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyRenderJobRepository:
    return SqlAlchemyRenderJobRepository(db)


def get_sheet_slot_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemySheetSlotRepository:
    return SqlAlchemySheetSlotRepository(db)


def get_slot_rule_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemySlotRuleRepository:
    return SqlAlchemySlotRuleRepository(db)


def get_template_layout_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyTemplateLayoutRepository:
    return SqlAlchemyTemplateLayoutRepository(db)


def get_export_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyExportRepository:
    return SqlAlchemyExportRepository(db)


def get_album_crud_service(
    albums: SqlAlchemyAlbumRepository = Depends(get_album_repository),
    events: SqlAlchemyEventTypeRepository = Depends(get_event_type_repository),
    db: AsyncSession = Depends(get_db),
) -> AlbumCrudService:
    return AlbumCrudService(albums=albums, events=events, sets=SqlAlchemyTemplateSetRepository(db))


def get_event_type_service(
    events: SqlAlchemyEventTypeRepository = Depends(get_event_type_repository),
) -> EventTypeService:
    return EventTypeService(events)


def get_template_catalog_service(
    templates: SqlAlchemyTemplateLayoutRepository = Depends(get_template_layout_repository),
) -> TemplateCatalogService:
    return TemplateCatalogService(templates)


def get_template_set_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyTemplateSetRepository:
    return SqlAlchemyTemplateSetRepository(db)


def get_template_set_service(
    sets: SqlAlchemyTemplateSetRepository = Depends(get_template_set_repository),
) -> TemplateSetService:
    return TemplateSetService(sets)


def get_album_workflow_service(
    db: AsyncSession = Depends(get_db),
    albums: SqlAlchemyAlbumRepository = Depends(get_album_repository),
    templates: SqlAlchemyTemplateLayoutRepository = Depends(get_template_layout_repository),
    sheets_slots: SqlAlchemySheetSlotRepository = Depends(get_sheet_slot_repository),
    identities: SqlAlchemyIdentityRegistrationRepository = Depends(get_identity_repository),
    render_jobs: SqlAlchemyRenderJobRepository = Depends(get_render_job_repository),
    export_repo: SqlAlchemyExportRepository = Depends(get_export_repository),
) -> AlbumWorkflowService:
    return AlbumWorkflowService(
        albums=albums,
        templates=templates,
        sheets_slots=sheets_slots,
        identities=identities,
        render_jobs=render_jobs,
        export_repo=export_repo,
        session=db,
    )


def get_image_album_service(
    albums: SqlAlchemyAlbumRepository = Depends(get_album_repository),
    images: SqlAlchemyImageRepository = Depends(get_image_repository),
) -> ImageAlbumService:
    return ImageAlbumService(albums, images)


def get_slot_rule_service(
    slots: SqlAlchemySheetSlotRepository = Depends(get_sheet_slot_repository),
    rules: SqlAlchemySlotRuleRepository = Depends(get_slot_rule_repository),
) -> SlotRuleService:
    return SlotRuleService(slots, rules)


def get_slot_assignment_service(
    sheets_slots: SqlAlchemySheetSlotRepository = Depends(get_sheet_slot_repository),
    images: SqlAlchemyImageRepository = Depends(get_image_repository),
) -> SlotAssignmentService:
    return SlotAssignmentService(sheets_slots, images)


def get_role_pack_repository(db: AsyncSession = Depends(get_db)) -> SqlAlchemyRolePackRepository:
    return SqlAlchemyRolePackRepository(db)


def get_role_pack_service(
    packs: SqlAlchemyRolePackRepository = Depends(get_role_pack_repository),
    albums: SqlAlchemyAlbumRepository = Depends(get_album_repository),
    events: SqlAlchemyEventTypeRepository = Depends(get_event_type_repository),
) -> RolePackService:
    return RolePackService(packs=packs, albums=albums, events=events)
