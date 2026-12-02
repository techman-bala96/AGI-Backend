"""Per-event role pack APIs (CORE-02)."""
from fastapi import APIRouter, Depends

from ...api.deps import get_role_pack_service
from ...schemas.role_pack import (
    AlbumRolePacksUpdate,
    CustomRoleCreate,
    RolePackResponse,
    RolePackRoleResponse,
)
from ...services.role_pack_service import RolePackService

router = APIRouter()


def _pack_response(p) -> RolePackResponse:
    return RolePackResponse(
        id=p.id,
        slug=p.slug,
        name=p.name,
        description=p.description,
        version=p.version,
        is_system=bool(p.is_system),
        created_at=p.created_at,
        roles=[
            RolePackRoleResponse.model_validate(r)
            for r in sorted(p.roles or [], key=lambda x: x.sort_order or 0)
        ],
    )


@router.get("/", response_model=list[RolePackResponse])
async def list_role_packs(svc: RolePackService = Depends(get_role_pack_service)):
    return [_pack_response(p) for p in await svc.list_packs()]


@router.get("/by-event/{event_slug}", response_model=RolePackResponse | None)
async def get_role_pack_for_event(event_slug: str, svc: RolePackService = Depends(get_role_pack_service)):
    p = await svc.get_pack_for_event_slug(event_slug)
    return _pack_response(p) if p else None


@router.get("/album/{album_id}", response_model=list[RolePackResponse])
async def list_album_role_packs(album_id: int, svc: RolePackService = Depends(get_role_pack_service)):
    return [_pack_response(p) for p in await svc.list_for_album(album_id)]


@router.put("/album/{album_id}", response_model=list[RolePackResponse])
async def set_album_role_packs(
    album_id: int,
    payload: AlbumRolePacksUpdate,
    svc: RolePackService = Depends(get_role_pack_service),
):
    packs = await svc.set_album_packs(album_id, payload.pack_slugs, payload.primary_slug)
    return [_pack_response(p) for p in packs]


@router.post("/{pack_slug}/roles", response_model=RolePackRoleResponse)
async def add_custom_role(
    pack_slug: str,
    payload: CustomRoleCreate,
    svc: RolePackService = Depends(get_role_pack_service),
):
    role = await svc.add_custom_role(
        pack_slug,
        key=payload.key,
        label=payload.label,
        group_key=payload.group_key,
        side=payload.side,
        album_id=payload.album_id,
    )
    return RolePackRoleResponse.model_validate(role)


@router.get("/{slug_or_id}", response_model=RolePackResponse)
async def get_role_pack(slug_or_id: str, svc: RolePackService = Depends(get_role_pack_service)):
    return _pack_response(await svc.get_pack(slug_or_id))
