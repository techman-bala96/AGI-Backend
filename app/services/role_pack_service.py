"""Role pack listing, seeding, album attachment, custom roles."""
from __future__ import annotations

from fastapi import HTTPException

from ..models.models import RolePack, RolePackRole
from ..repositories.album_repository import AlbumRepository
from ..repositories.event_type_repository import EventTypeRepository
from ..repositories.role_pack_repository import RolePackRepository
from ..services.role_pack_seed import packs_with_shared


class RolePackService:
    def __init__(
        self,
        packs: RolePackRepository,
        albums: AlbumRepository | None = None,
        events: EventTypeRepository | None = None,
    ) -> None:
        self._packs = packs
        self._albums = albums
        self._events = events

    async def ensure_seeded(self) -> int:
        """Idempotent seed of system role packs. Returns number of packs created."""
        if await self._packs.count_packs() > 0:
            return 0
        created = 0
        for spec in packs_with_shared():
            pack = RolePack(
                slug=spec["slug"],
                name=spec["name"],
                description=spec.get("description"),
                version="1.0",
                is_system=True,
            )
            await self._packs.add_pack(pack)
            await self._packs.flush()
            for i, role in enumerate(spec["roles"]):
                await self._packs.add_role(
                    RolePackRole(
                        role_pack_id=pack.id,
                        key=role["key"],
                        label=role["label"],
                        group_key=role.get("group"),
                        side=role.get("side"),
                        is_exclude_default=bool(role.get("exclude")),
                        sort_order=i,
                        is_custom=False,
                    )
                )
            created += 1
        await self._packs.commit()
        return created

    async def list_packs(self) -> list[RolePack]:
        await self.ensure_seeded()
        return await self._packs.list_packs()

    async def get_pack(self, slug_or_id: str) -> RolePack:
        await self.ensure_seeded()
        pack = None
        if slug_or_id.isdigit():
            pack = await self._packs.get_by_id(int(slug_or_id))
        if not pack:
            pack = await self._packs.get_by_slug(slug_or_id)
        if not pack:
            raise HTTPException(status_code=404, detail="Role pack not found")
        return pack

    async def get_pack_for_event_slug(self, event_slug: str) -> RolePack | None:
        await self.ensure_seeded()
        from ..services.role_pack_seed import ROLE_PACKS

        slug = (event_slug or "").strip().lower().replace(" ", "_").replace("-", "_")
        # baby-shower → baby_shower via replace; also try original
        candidates = {slug, event_slug.strip().lower(), event_slug.strip().lower().replace("_", "-")}
        for pack in ROLE_PACKS:
            for es in pack.get("event_type_slugs") or []:
                es_n = es.lower().replace(" ", "_").replace("-", "_")
                if es_n in candidates or es.lower() in candidates:
                    return await self._packs.get_by_slug(pack["slug"])
        # fallback: event slug equals pack slug
        return await self._packs.get_by_slug(slug)

    async def list_for_album(self, album_id: int) -> list[RolePack]:
        if not self._albums:
            raise HTTPException(status_code=500, detail="Album repository not configured")
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        await self.ensure_seeded()
        links = await self._packs.list_album_packs(album_id)
        if links:
            packs = []
            for link in links:
                p = await self._packs.get_by_id(link.role_pack_id)
                if p:
                    packs.append(p)
            return packs
        # Auto-resolve from event type
        if self._events and album.event_type_id:
            event = await self._events.get_by_id(album.event_type_id)
            if event:
                pack = None
                if getattr(event, "default_role_pack_slug", None):
                    pack = await self._packs.get_by_slug(event.default_role_pack_slug)
                if not pack:
                    pack = await self.get_pack_for_event_slug(event.slug or "")
                if pack:
                    await self._packs.set_album_packs(album_id, [pack.id], pack.id)
                    await self._packs.commit()
                    return [pack]
        # Ultimate fallback: wedding
        pack = await self._packs.get_by_slug("wedding")
        return [pack] if pack else []

    async def set_album_packs(self, album_id: int, pack_slugs: list[str], primary_slug: str | None = None) -> list[RolePack]:
        if not self._albums:
            raise HTTPException(status_code=500, detail="Album repository not configured")
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        await self.ensure_seeded()
        pack_ids: list[int] = []
        primary_id = None
        for slug in pack_slugs:
            pack = await self._packs.get_by_slug(slug)
            if not pack:
                raise HTTPException(status_code=404, detail=f"Role pack not found: {slug}")
            pack_ids.append(pack.id)
            if primary_slug and slug == primary_slug:
                primary_id = pack.id
        if not pack_ids:
            raise HTTPException(status_code=400, detail="At least one role pack required")
        await self._packs.set_album_packs(album_id, pack_ids, primary_id or pack_ids[0])
        await self._packs.commit()
        return await self.list_for_album(album_id)

    async def add_custom_role(
        self,
        pack_slug: str,
        *,
        key: str,
        label: str,
        group_key: str | None = None,
        side: str | None = None,
        album_id: int | None = None,
    ) -> RolePackRole:
        pack = await self.get_pack(pack_slug)
        key_norm = (key or "").strip().lower().replace(" ", "_").replace("-", "_")
        if not key_norm:
            raise HTTPException(status_code=400, detail="role key required")
        for existing in pack.roles or []:
            if existing.key == key_norm and (not album_id or existing.album_id == album_id):
                raise HTTPException(status_code=409, detail="Role key already exists in pack")
        role = RolePackRole(
            role_pack_id=pack.id,
            key=key_norm,
            label=label or key_norm,
            group_key=group_key,
            side=side,
            is_exclude_default=False,
            sort_order=1000 + len(pack.roles or []),
            is_custom=True,
            album_id=album_id,
        )
        await self._packs.add_role(role)
        await self._packs.commit()
        await self._packs.refresh(role)
        return role
