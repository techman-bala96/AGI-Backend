"""Album lifecycle beyond CRUD: template selection, identities, render, dashboard (repository-backed)."""
from __future__ import annotations

import asyncio
import re
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select

from ..core.pii_encryption import decrypt_pii, encrypt_pii
from ..models.models import (
    IdentityRegistration,
    RenderJob,
    Sheet,
    Slot,
    SlotRule,
    Template,
    TemplateSheet,
)
from ..repositories.album_repository import AlbumRepository
from ..repositories.export_repository import ExportRepository
from ..repositories.identity_repository import IdentityRegistrationRepository
from ..repositories.render_job_repository import RenderJobRepository
from ..repositories.sheet_slot_repository import SheetSlotRepository
from ..repositories.template_layout_repository import TemplateLayoutRepository
from ..schemas.album import (
    BackgroundConfigUpdate,
    DashboardAlbumSummary,
    SelectTemplateRequest,
)
from ..services.atu_templates import get_template as atu_get_template
from ..services.album_plan import library_cell, library_index, spread_order
from ..services.export import export_service
from ..services.catalog_slots import frame_from_atu_slot, norm_orientation, sheet_groups
from ..services.identity_samples import finalize_identity_from_sample_keys
from ..services.matching import slot_matching_service
from ..services.slot_brief import build_slot_instructions, rule_fields_from_instructions
from ..services.storage import storage_service
from .slot_mask import fold_u as _page_fold
from .story_order import chapter_of
from ..repositories.slot_matching_repository import SqlAlchemySlotMatchingRepository
from ..worker import celery_app


def _broker_up() -> bool:
    from ..core.broker import broker_up

    return broker_up()


def _progress_message(status: str) -> str:
    m = {
        "CONFIGURING": "Configure album",
        "CONFIGURING_TEMPLATE_SELECTED": "Select template",
        "READY_FOR_AUTO_FILL": "Ready for auto-fill",
        "AUTO_FILL_RUNNING": "Auto-filling slots...",
        "AUTO_FILLED": "Ready to review & render",
        "RENDER_RUNNING": "Rendering print files...",
        "READY": "Completed",
        "FAILED": "Failed",
        "QUEUED": "Queued",
        "PROCESSING": "Processing...",
    }
    return m.get(status, status)


class AlbumWorkflowService:
    def __init__(
        self,
        albums: AlbumRepository,
        templates: TemplateLayoutRepository,
        sheets_slots: SheetSlotRepository,
        identities: IdentityRegistrationRepository,
        render_jobs: RenderJobRepository,
        export_repo: ExportRepository,
        session,
    ) -> None:
        self._albums = albums
        self._templates = templates
        self._sheets_slots = sheets_slots
        self._identities = identities
        self._render_jobs = render_jobs
        self._export_repo = export_repo
        self._session = session


    def _sheet_defs_from_template(self, detail: dict) -> list[tuple[int, list[dict]]]:
        canvas_w = float(detail.get("canvas_width") or 1) or 1
        canvas_h = float(detail.get("canvas_height") or 1) or 1
        sheet_defs: list[tuple[int, list[dict]]] = []
        for sheet_index, raw_slots, _meta in sheet_groups(detail):
            frames = [
                frame_from_atu_slot(slot, canvas_w, canvas_h, idx)
                for idx, slot in enumerate(raw_slots)
                if isinstance(slot, dict)
            ]
            sheet_defs.append((sheet_index, frames))
        return sheet_defs

    async def select_atu_template(self, album_id: int, payload: SelectTemplateRequest) -> dict[str, Any]:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        if payload.template_id.startswith("set:"):
            return await self._select_admin_set(album, payload.template_id.split("set:", 1)[1].strip())
        if payload.template_id.startswith("drive:"):
            from .drive_catalog import drive_detail

            atu_template = drive_detail(payload.template_id)
            if not atu_template:
                raise HTTPException(status_code=404, detail="Drive template not found")
            atu_template_id = payload.template_id
        elif payload.template_id.startswith("atu:"):
            atu_template_id = payload.template_id.split("atu:", 1)[1].strip()
            if not atu_template_id:
                raise HTTPException(status_code=400, detail="Invalid ATU template id")
            try:
                atu_template = await asyncio.to_thread(atu_get_template, atu_template_id)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to fetch ATU template: {exc}") from exc
        else:
            raise HTTPException(status_code=400, detail="Template id must be atu:<id>, set:<id>, or drive:<id>")

        library = library_cell(atu_template) if not str(atu_template_id).startswith("drive:") else None
        sheet_defs: list[tuple[int, list[dict]]] = []
        sheets_meta: list[dict] = []
        if library:
            from ..services.atu_templates import list_templates as atu_list_templates

            try:
                cell_templates = await asyncio.to_thread(
                    atu_list_templates,
                    event_type=atu_template.get("event_type"),
                    orientation=album.orientation,
                    sheet_size=library["size"],
                    style_family=atu_template.get("style_family"),
                )
                by_index = {}
                for item in cell_templates:
                    m = re.search(r"spread (\d+)", str(item.get("style_type") or ""))
                    if m:
                        by_index[int(m.group(1))] = item["id"]
                order = spread_order(library_index(atu_template), list(by_index), len(by_index))
                details = []
                for ix in order:
                    ident = by_index.get(ix)
                    detail = atu_template if str(ident) == str(atu_template_id) else await asyncio.to_thread(
                        atu_get_template, ident
                    )
                    details.append((ix, detail))
                running = 0
                for ix, detail in details:
                    for _si, frames in self._sheet_defs_from_template(detail):
                        sheet_defs.append((running, frames))
                        sheets_meta.append({"sheet_index": running, "engine_index": ix, "frames": frames})
                        running += 1
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to build the spread plan: {exc}") from exc
        else:
            sheet_defs = self._sheet_defs_from_template(atu_template)
            sheets_meta = [{"sheet_index": idx, "frames": frames} for idx, frames in sheet_defs]

        if not sheet_defs:
            raise HTTPException(status_code=400, detail="Template has no sheets or slots")

        await self._replace_album_sheets(album_id)

        if atu_template.get("orientation"):
            album.orientation = norm_orientation(atu_template.get("orientation"))
        if atu_template.get("sheet_size"):
            album.album_size = atu_template.get("sheet_size")
        album.sheet_count = len(sheet_defs)
        template = Template(
            event_type_id=album.event_type_id,
            orientation=album.orientation,
            sheet_size=album.album_size,
            min_sheets=len(sheet_defs),
            max_sheets=len(sheet_defs),
            preview_image_url=atu_template.get("preview_url"),
            template_json={
                "source": "ATU",
                "atu_template_id": atu_template_id,
                "style_tags": [atu_template.get("style_type")] if atu_template.get("style_type") else [],
                "sheet_count": len(sheet_defs),
                "sheets": sheets_meta,
                **({"library": library} if library else {}),
            },
            version="psd-blueprint-v1",
            is_public=True,
            owner_id=album.user_id,
        )
        await self._templates.add_template(template)
        await self._templates.flush()
        for order, (sheet_index, frames) in enumerate(sheet_defs):
            meta = sheets_meta[order] if order < len(sheets_meta) else {}
            layout = {
                "frames": frames,
                "sheet_index": sheet_index,
                "preview_url": atu_template.get("preview_url"),
                **({"engine_index": meta["engine_index"]} if "engine_index" in meta else {}),
            }
            await self._templates.add_template_sheet(
                TemplateSheet(template_id=template.id, sheet_index=sheet_index, layout_json=layout)
            )
            sheet = Sheet(album_id=album_id, order=order, layout_json=layout)
            await self._sheets_slots.add_sheet(sheet)
            await self._sheets_slots.flush()
            for j, frame in enumerate(frames):
                instructions = frame.get("instructions") or {}
                slot = Slot(
                    sheet_id=sheet.id,
                    slot_id_in_layout=frame.get("slot_id", f"slot_{j}"),
                    x_pct=float(frame.get("x_pct", 0)),
                    y_pct=float(frame.get("y_pct", 0)),
                    width_pct=float(frame.get("w_pct", frame.get("width_pct", 100))),
                    height_pct=float(frame.get("h_pct", frame.get("height_pct", 100))),
                    z_index=int(frame.get("z_index", j)),
                    instructions=instructions,
                )
                await self._sheets_slots.add_slot(slot)
                await self._sheets_slots.flush()
                fields = rule_fields_from_instructions(instructions)
                self._session.add(
                    SlotRule(
                        slot_id=slot.id,
                        must_include_roles=fields["must_include_roles"] or None,
                        must_exclude_roles=fields["must_exclude_roles"] or None,
                        min_faces=fields["min_faces"],
                        max_faces=fields["max_faces"],
                        pose_type=fields["pose_type"],
                        required_objects=fields["required_objects"] or None,
                        scene_type=instructions.get("scene_type"),
                        chapter=instructions.get("chapter"),
                        priority=j,
                        min_quality_score=0.12,
                    )
                )
        album.template_id = template.id
        album.status = "CONFIGURING_TEMPLATE_SELECTED"
        await self._albums.commit()
        return {
            "message": "Template selected",
            "album_id": album_id,
            "template_id": template.id,
            "sheet_count": len(sheet_defs),
            "slot_count": sum(len(frames) for _, frames in sheet_defs),
        }

    async def _select_admin_set(self, album, raw_set_id: str) -> dict[str, Any]:
        from ..models.models import TemplateSet

        try:
            set_id = int(raw_set_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid template set id") from exc
        result = await self._session.execute(select(TemplateSet).where(TemplateSet.id == set_id))
        row = result.scalar_one_or_none()
        if row is None or row.status != "published":
            raise HTTPException(status_code=404, detail="Published template set not found")
        owner = getattr(album, "owner_id", None) or getattr(album, "user_id", None)
        if (row.visibility or "global") == "private" and row.owner_user_id != owner:
            raise HTTPException(status_code=404, detail="Published template set not found")
        await self._session.refresh(row, attribute_names=["files"])
        accepted = [item for item in (row.files or []) if item.status == "accepted" and item.blueprint]
        if not accepted:
            raise HTTPException(status_code=409, detail="Template set has no accepted PSD")
        from .template_set_service import frames_from_blueprint

        await self._replace_album_sheets(album.id)
        sheets_payload = []
        for index, item in enumerate(sorted(accepted, key=lambda file: file.sort_order or 0)):
            bp = item.blueprint or {}
            if bp and item.psd_path:
                from .slot_split import normalize_blueprint

                bp, _ = await asyncio.to_thread(normalize_blueprint, item.psd_path, bp, item.filename)
                if bp is not item.blueprint:
                    item.blueprint = bp
                    item.slot_count = len(bp.get("slots") or [])
            from .slot_shape import slot_masks

            shapes = None
            if any(slot.get("design_path") for slot in bp.get("slots") or []):
                shapes = {}
            elif item.psd_path:
                from .slot_visibility import cached_visible_paths

                try:
                    shapes = await asyncio.to_thread(cached_visible_paths, item.psd_path, bp)
                except Exception:  # noqa: BLE001 - a shape we cannot read falls back to the box
                    shapes = None
            sheets_payload.append({"sheet_index": index, "frames": frames_from_blueprint(bp, slot_masks(bp, shapes))})
        template = Template(
            event_type_id=album.event_type_id,
            orientation=album.orientation,
            sheet_size=row.sheet_size,
            min_sheets=1,
            max_sheets=len(sheets_payload),
            preview_image_url=None,
            template_json={
                "source": "admin_template_set",
                "template_set_id": row.id,
                "style_tags": [row.name],
                "sheets": sheets_payload,
            },
            version=str(row.version),
            is_public=True,
            owner_id=album.user_id,
        )
        await self._templates.add_template(template)
        await self._templates.flush()
        for sheet_def in sheets_payload:
            await self._templates.add_template_sheet(
                TemplateSheet(
                    template_id=template.id,
                    sheet_index=sheet_def["sheet_index"],
                    layout_json={"frames": sheet_def["frames"]},
                )
            )
        album.template_id = template.id
        album.template_set_id = row.id
        album.style_family = row.look
        album.album_size = row.sheet_size
        album.status = "CONFIGURING_TEMPLATE_SELECTED"
        template_sheets = await self._templates.list_sheets_ordered(template.id)
        # Every sheet of the chosen set becomes an album sheet (an album started with one sheet still gets all of them).
        album.sheet_count = max(int(album.sheet_count or 0), len(template_sheets))
        for i in range(album.sheet_count):
            ts = template_sheets[i % len(template_sheets)]
            sheet = Sheet(album_id=album.id, order=i, layout_json=ts.layout_json)
            await self._sheets_slots.add_sheet(sheet)
            await self._sheets_slots.flush()
            fr = (ts.layout_json or {}).get("frames", []) if isinstance(ts.layout_json, dict) else []
            for j, frame in enumerate(fr):
                instructions = frame.get("instructions") or {}
                slot = Slot(
                    sheet_id=sheet.id,
                    slot_id_in_layout=frame.get("slot_id", f"slot_{j}"),
                    x_pct=float(frame.get("x_pct", 0)),
                    y_pct=float(frame.get("y_pct", 0)),
                    width_pct=float(frame.get("w_pct", frame.get("width_pct", 100))),
                    height_pct=float(frame.get("h_pct", frame.get("height_pct", 100))),
                    z_index=int(frame.get("z_index", j)),
                    instructions=instructions,
                )
                await self._sheets_slots.add_slot(slot)
                await self._sheets_slots.flush()
                fields = rule_fields_from_instructions(instructions)
                self._session.add(
                    SlotRule(
                        slot_id=slot.id,
                        must_include_roles=fields["must_include_roles"] or None,
                        must_exclude_roles=fields["must_exclude_roles"] or None,
                        min_faces=fields["min_faces"],
                        max_faces=fields["max_faces"],
                        pose_type=fields["pose_type"],
                        required_objects=fields["required_objects"] or None,
                        scene_type=instructions.get("scene_type"),
                        chapter=instructions.get("chapter"),
                        priority=j,
                        min_quality_score=0.12,
                    )
                )
        await self._albums.commit()
        return {
            "message": "Template set selected",
            "album_id": album.id,
            "template_id": template.id,
            "template_set_id": row.id,
            "source": "admin",
        }

    async def _replace_album_sheets(self, album_id: int) -> None:
        """Drop previous spreads so selecting another catalog template replaces them."""
        from sqlalchemy import delete, select

        sheet_ids = list(
            (
                await self._session.execute(select(Sheet.id).where(Sheet.album_id == album_id))
            ).scalars()
        )
        if not sheet_ids:
            return
        slot_ids = list(
            (
                await self._session.execute(select(Slot.id).where(Slot.sheet_id.in_(sheet_ids)))
            ).scalars()
        )
        if slot_ids:
            await self._session.execute(delete(SlotRule).where(SlotRule.slot_id.in_(slot_ids)))
            await self._session.execute(delete(Slot).where(Slot.id.in_(slot_ids)))
        await self._session.execute(delete(Sheet).where(Sheet.id.in_(sheet_ids)))
        await self._session.flush()

    async def create_identity(
        self,
        album_id: int,
        label: str,
        *,
        role_key: str | None = None,
        role_pack_role_id: int | None = None,
        group_key: str | None = None,
        side: str | None = None,
        related_to_id: int | None = None,
    ):
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        rk = (role_key or "").strip().lower().replace(" ", "_").replace("-", "_") or None
        ident = IdentityRegistration(
            album_id=album_id,
            label=encrypt_pii(label) or label or "Unnamed",
            role_key=rk,
            role_pack_role_id=role_pack_role_id,
            group_key=group_key,
            side=side,
            related_to_id=related_to_id,
            face_embeddings_avg=None,
            sample_image_ids=[],
            crop_previews=[],
        )
        await self._identities.add(ident)
        await self._identities.commit()
        await self._identities.refresh(ident)
        return ident, label

    async def update_identity(
        self,
        album_id: int,
        identity_id: int,
        *,
        label: str | None = None,
        role_key: str | None = None,
        role_pack_role_id: int | None = None,
        group_key: str | None = None,
        side: str | None = None,
        related_to_id: int | None = None,
        crop_previews: list | None = None,
    ):
        ident = await self._identities.get_by_album_and_id(album_id, identity_id)
        if not ident:
            raise HTTPException(status_code=404, detail="Identity not found")
        if label is not None:
            ident.label = encrypt_pii(label) or label
        if role_key is not None:
            ident.role_key = role_key.strip().lower().replace(" ", "_").replace("-", "_") or None
        if role_pack_role_id is not None:
            ident.role_pack_role_id = role_pack_role_id
        if group_key is not None:
            ident.group_key = group_key
        if side is not None:
            ident.side = side
        if related_to_id is not None:
            ident.related_to_id = related_to_id
        if crop_previews is not None:
            ident.crop_previews = crop_previews
        await self._identities.commit()
        await self._identities.refresh(ident)
        return ident

    async def slot_briefing(self, album_id: int) -> list[dict[str, Any]]:
        """Pre-upload per-slot briefing for M2 (instructions + role keys + resolved IDs)."""
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        identities = await self._identities.list_by_album(album_id)
        role_to_ids: dict[str, list[int]] = {}
        for ident in identities:
            key = (ident.role_key or "").strip().lower()
            if key:
                role_to_ids.setdefault(key, []).append(ident.id)
        sheets = await self._sheets_slots.list_sheets_for_album_ordered(album_id)
        out: list[dict[str, Any]] = []
        for sheet in sheets:
            slots = await self._sheets_slots.list_slots_for_sheet_ordered(sheet.id)
            for slot in slots:
                ins = slot.instructions if isinstance(slot.instructions, dict) else {}
                include_roles = list(ins.get("must_include_roles") or [])
                exclude_roles = list(ins.get("must_exclude_roles") or [])
                out.append(
                    {
                        "sheet_id": sheet.id,
                        "sheet_order": sheet.order,
                        "slot_id": slot.id,
                        "slot_name": slot.slot_id_in_layout,
                        "instruction_text": ins.get("text"),
                        "scene_type": ins.get("scene_type"),
                        "chapter": ins.get("chapter"),
                        "must_include_roles": include_roles,
                        "must_exclude_roles": exclude_roles,
                        "min_faces": ins.get("min_faces"),
                        "max_faces": ins.get("max_faces"),
                        "pose_type": ins.get("pose_type"),
                        "required_objects": ins.get("required_objects") or [],
                        "resolved_must_include_identity_ids": [
                            iid for r in include_roles for iid in role_to_ids.get(r, [])
                        ],
                        "resolved_must_exclude_identity_ids": [
                            iid for r in exclude_roles for iid in role_to_ids.get(r, [])
                        ],
                        "brief": ins.get("brief"),
                        "status": slot.status,
                        "image_id": slot.image_id,
                    }
                )
        return out

    async def sync_slot_rules_from_identities(self, album_id: int) -> dict[str, Any]:
        """Resolve role keys on SlotRules to identity IDs after Faces registration."""
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        identities = await self._identities.list_by_album(album_id)
        role_to_ids: dict[str, list[int]] = {}
        for ident in identities:
            key = (ident.role_key or "").strip().lower()
            if key:
                role_to_ids.setdefault(key, []).append(ident.id)
        sheets = await self._sheets_slots.list_sheets_for_album_ordered(album_id)
        updated = 0
        for sheet in sheets:
            slots = await self._sheets_slots.list_slots_for_sheet_ordered(sheet.id)
            for slot in slots:
                result = await self._session.execute(select(SlotRule).where(SlotRule.slot_id == slot.id))
                rule = result.scalars().first()
                ins = slot.instructions if isinstance(slot.instructions, dict) else {}
                include_roles = list(
                    (rule.must_include_roles if rule and rule.must_include_roles else None)
                    or ins.get("must_include_roles")
                    or []
                )
                exclude_roles = list(
                    (rule.must_exclude_roles if rule and rule.must_exclude_roles else None)
                    or ins.get("must_exclude_roles")
                    or []
                )
                include_ids = [iid for r in include_roles for iid in role_to_ids.get(r, [])]
                exclude_ids = [iid for r in exclude_roles for iid in role_to_ids.get(r, [])]
                if not rule:
                    fields = rule_fields_from_instructions(ins)
                    rule = SlotRule(
                        slot_id=slot.id,
                        must_include_roles=include_roles or None,
                        must_exclude_roles=exclude_roles or None,
                        must_include=include_ids or None,
                        must_not_include=exclude_ids or None,
                        min_faces=fields["min_faces"],
                        max_faces=fields["max_faces"],
                        pose_type=fields["pose_type"],
                        required_objects=fields["required_objects"] or None,
                        scene_type=ins.get("scene_type"),
                        chapter=ins.get("chapter"),
                    )
                    self._session.add(rule)
                else:
                    rule.must_include = include_ids or rule.must_include
                    rule.must_not_include = exclude_ids or rule.must_not_include
                    rule.must_include_roles = include_roles or rule.must_include_roles
                    rule.must_exclude_roles = exclude_roles or rule.must_exclude_roles
                updated += 1
        await self._albums.commit()
        return {"message": "Slot rules synced from identities", "slots_updated": updated}

    async def list_identities(self, album_id: int) -> list[IdentityRegistration]:
        return await self._identities.list_by_album(album_id)

    async def presigned_identity_sample_upload(
        self, album_id: int, identity_id: int, filename: str
    ) -> tuple[str, str]:
        ident = await self._identities.get_by_album_and_id(album_id, identity_id)
        if not ident:
            raise HTTPException(status_code=404, detail="Identity not found")
        return self._presigned_identity_sample(album_id, identity_id, filename)

    def _presigned_identity_sample(self, album_id: int, identity_id: int, filename: str) -> tuple[str, str]:
        ext = filename.split(".")[-1].lower() if "." in filename else "jpg"
        if ext not in ("jpg", "jpeg", "png", "webp"):
            ext = "jpg"
        key = storage_service.key_identity_sample(album_id, identity_id, str(uuid.uuid4()), ext)
        url = storage_service.get_presigned_upload_url(key, content_type=f"image/{ext}", expires_in=3600)
        return url, key

    async def finalize_identity_samples(
        self, album_id: int, identity_id: int, sample_keys: list[str]
    ) -> None:
        ident = await self._identities.get_by_album_and_id(album_id, identity_id)
        if not ident:
            raise HTTPException(status_code=404, detail="Identity not found")
        centroid, err = await finalize_identity_from_sample_keys(identity_id, album_id, sample_keys)
        if err:
            raise HTTPException(status_code=400, detail=err)
        ident.face_embeddings_avg = centroid
        ident.sample_image_ids = sample_keys
        await self._identities.commit()

    async def set_background_config(self, album_id: int, payload: BackgroundConfigUpdate) -> None:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        album.background_config = {
            "global_default_rgb": payload.global_default_rgb,
            "global_default_hex": payload.global_default_hex,
            "per_sheet_overrides": payload.per_sheet_overrides,
        }
        await self._albums.commit()

    async def _needs_for_album(self, album_id: int, by_role: dict, idents: list) -> tuple[list, dict]:
        from .fill_assign import SlotIn

        needs = []
        slot_by_key = {}
        sheets = await self._sheets_slots.list_sheets_for_album_ordered(album_id)
        order = 0
        for sheet in sheets:
            for slot in await self._sheets_slots.list_slots_for_sheet_ordered(sheet.id):
                if slot.status == "MANUAL_OVERRIDE" and slot.image_id:
                    order += 1
                    continue
                ins = slot.instructions or {}
                rule = (
                    await self._session.execute(select(SlotRule).where(SlotRule.slot_id == slot.id))
                ).scalar_one_or_none()
                required: set[str] = {str(i) for i in ((rule.must_include if rule else None) or [])}
                roles = set(ins.get("must_include_roles") or [])
                if rule and rule.must_include_roles:
                    roles |= set(rule.must_include_roles)
                for role in roles:
                    for ident in by_role.get(role, []):
                        required.add(str(ident.id))
                names = {
                    str(ident.id): (decrypt_pii(ident.label) or ident.role_key or f"Person {ident.id}")
                    for ident in idents
                }
                min_c = int(ins.get("min_faces") or 0)
                max_c = int(ins.get("max_faces") if ins.get("max_faces") is not None else 99)
                if rule and rule.min_faces:
                    min_c = max(min_c, int(rule.min_faces))
                if rule and rule.max_faces:
                    max_c = int(rule.max_faces)
                width = float(slot.width_pct or 10)
                height = float(slot.height_pct or 10) or 1
                needs.append(
                    SlotIn(
                        id=str(slot.id),
                        required=required,
                        names=names,
                        roles=roles,
                        min_count=min_c,
                        max_count=max_c,
                        aspect=(width / height) * (28 / 15),
                        optional=bool(ins.get("optional")),
                        shot_type=str(ins.get("shot_type") or ins.get("scene_type") or ""),
                        mask=ins.get("mask") if isinstance(ins.get("mask"), dict) else None,
                        chapter=str(ins.get("chapter") or ""),
                        content=str(ins.get("content_type") or ("detail" if ins.get("shot_type") == "detail" else "people")),
                        fold_u=_page_fold(float(slot.x_pct or 0), float(slot.width_pct or 0)),
                        order=order,
                        x_pct=float(slot.x_pct or 0),
                        y_pct=float(slot.y_pct or 0),
                        w_pct=float(slot.width_pct or 0),
                        h_pct=float(slot.height_pct or 0),
                        compound_group=str(ins.get("compound_group") or ""),
                        compound_fill=str(ins.get("compound_fill") or ""),
                        compound_op=str(ins.get("compound_op") or "add"),
                        sheet=str(slot.sheet_id or ""),
                    )
                )
                from .layer_info_fill import apply_layer_info, effective_info

                needs[-1] = apply_layer_info(needs[-1], effective_info(ins), by_role)
                slot_by_key[str(slot.id)] = slot
                order += 1
        return needs, slot_by_key

    async def _switch_to_full_cover(self, album_id: int, by_role: dict, names: dict, photos: list) -> str | None:
        """Move to a Drive sheet whose every hole passes the 3-stage gate, when the current one cannot."""
        from .drive_catalog import drive_detail, drive_templates
        from .fill_assign import SlotIn, assign

        album = await self._albums.get_by_id(album_id)
        if not album or not album.template_id:
            return None
        template = await self._session.get(Template, album.template_id)
        tj = (template.template_json or {}) if template else {}
        # A template set the user picked is their layout: fill it, never swap it for a Drive sheet.
        if getattr(album, "template_set_id", None) or tj.get("source") == "admin_template_set" or tj.get("template_set_id"):
            return None
        current_id = tj.get("atu_template_id")
        usable = [p for p in photos if not p.culled and not p.corrupt]

        def cover(template_id: str) -> tuple[int, int, float]:
            detail = drive_detail(template_id)
            if not detail:
                return 0, 0, 0.0
            needs = []
            area = 0.0
            for order, slot in enumerate(detail.get("slots") or []):
                brief = slot.get("slot_brief") or {}
                roles = set(brief.get("must_include_roles") or [])
                required = set()
                for role in roles:
                    for ident in by_role.get(role, []):
                        required.add(str(ident.id))
                norm = slot.get("bbox_norm") or {}
                width = float(norm.get("w") or 0.1) * 100
                height = float(norm.get("h") or 0.1) * 100 or 1
                area += width * height
                needs.append(
                    SlotIn(
                        id=f"plan-{order}",
                        required=required,
                        names=names,
                        roles=roles,
                        min_count=int(brief.get("min_faces") or 0),
                        max_count=int(brief.get("max_faces") if brief.get("max_faces") is not None else 99),
                        aspect=(width / height) * (28 / 15),
                        shot_type=str(brief.get("scene_type") or ""),
                        mask=slot.get("mask") if isinstance(slot.get("mask"), dict) else None,
                        order=order,
                    )
                )
            placed = assign(needs, usable)
            exact = sum(1 for row in placed if row.photo_id and row.match == "exact")
            return exact, len(needs), area

        best: tuple[tuple[int, float], str] | None = None
        for item in drive_templates():
            exact, total, area = cover(item.id)
            if total and exact == total:
                rank = (exact, area)
                if best is None or rank > best[0]:
                    best = (rank, item.id)
        if best is None:
            return None
        if current_id:
            exact, total, _area = cover(current_id)
            if total and exact == total:
                return None
        if best[1] == current_id:
            return None
        await self.select_atu_template(album_id, SelectTemplateRequest(template_id=best[1]))
        return best[1]

    async def trigger_auto_fill(self, album_id: int) -> str:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        if album.template_id is None and album.style_family and album.album_size and album.event_type_id:
            event = album.event_type
            if event is None:
                from ..models.models import EventType

                found = await self._session.execute(select(EventType).where(EventType.id == album.event_type_id))
                event = found.scalar_one_or_none()
            if event is not None:
                from ..models.models import TemplateSet

                newest = await self._session.execute(
                    select(TemplateSet)
                    .where(
                        TemplateSet.event_slug == (event.slug or "").lower(),
                        TemplateSet.look == album.style_family,
                        TemplateSet.orientation == (album.orientation or "").lower(),
                        TemplateSet.sheet_size == album.album_size,
                        TemplateSet.status == "published",
                    )
                    .order_by(TemplateSet.published_at.desc(), TemplateSet.id.desc())
                )
                chosen = newest.scalars().first()
                if chosen is not None:
                    await self._select_admin_set(album, str(chosen.id))
                    album = await self._albums.get_by_id(album_id)
        album.status = "AUTO_FILL_RUNNING"
        await self._albums.commit()
        if _broker_up():
            try:
                celery_app.send_task("auto_fill_album", args=[album_id], queue="auto-fill")
                return "Auto-fill queued"
            except Exception:
                pass
        try:
            note = await self._fill_slots_in_order(album_id)
            current = await self._albums.get_by_id(album_id)
            if current:
                current.status = "AUTO_FILLED"
                await self._albums.commit()
            return note
        except HTTPException:
            raise
        except Exception:
            failed = await self._albums.get_by_id(album_id)
            if failed:
                failed.status = "FAILED"
                config = dict(failed.background_config or {})
                config["quality_gate"] = {
                    "passed": False,
                    "problems": ["Auto-fill could not place every photo. The spreads stay editable."],
                }
                failed.background_config = config
                await self._albums.commit()
            raise HTTPException(
                status_code=500,
                detail="Auto-fill could not place every photo. The spreads stay editable.",
            )

    async def _tag_faces(self, images: list, idents: list) -> None:
        """Name the registered people in every photo by comparing face vectors (pixels only).

        Each registered person's vector comes from their face photo(s); each
        uploaded photo keeps the vectors of its faces from the upload analysis
        (older uploads are analysed here once). Matches land in
        technical_metadata.face_identity_ids, which the fill reads as who is in
        the photo.
        """
        import asyncio

        from . import face_identity

        if not await asyncio.to_thread(face_identity.available):
            return
        from .fill_assign import MAIN_ROLES

        people: dict[str, object] = {}
        priors: dict[str, float] = {}
        for ident in idents:
            if (ident.role_key or "").lower().startswith("place:"):
                continue
            keys = [k for k in (ident.sample_image_ids or []) if isinstance(k, str)]
            vec = await asyncio.to_thread(_identity_vector_for_keys, tuple(keys)) if keys else None
            if vec is not None:
                people[str(ident.id)] = vec
                if (ident.role_key or "").lower() in MAIN_ROLES:
                    priors[str(ident.id)] = face_identity.MAIN_PRIOR
        for img in images:
            meta = dict(img.technical_metadata or {})
            faces = face_identity.stored_faces(meta)
            if faces is None and img.storage_path and storage_service.exists(img.storage_path):
                try:
                    data = storage_service.get_bytes(img.storage_path)
                    record = await asyncio.to_thread(face_identity.photo_faces_bytes, data)
                except Exception:
                    record = None
                if record:
                    meta.update(record)
                    faces = face_identity.stored_faces(meta)
            match = face_identity.match_faces(faces or [], people, priors=priors)
            meta["face_identity_ids"] = [int(i) for i in match["ids"]]
            meta["face_match_scores"] = match["scores"]
            meta["unknown_faces"] = match["unknown"]
            img.technical_metadata = meta

    async def _fill_slots_in_order(self, album_id: int) -> str:
        """Assign each usable photo to at most one hole. Exact people match, else a flagged partial."""
        from sqlalchemy import select

        from ..models.models import Image
        from .fill_assign import PhotoIn, SlotIn, assign, crop_containing, fuse_compound_groups, protected_box
        from .photo_assess import analyze_scene_bytes, assess_bytes, group_duplicates

        images = list(
            (await self._session.execute(select(Image).where(Image.album_id == album_id).order_by(Image.id))).scalars()
        )
        if not images:
            return "No photos uploaded."
        records = []
        for img in images:
            meta = dict(img.technical_metadata or {})
            if not meta.get("phash") and img.storage_path and storage_service.exists(img.storage_path):
                try:
                    report = assess_bytes(storage_service.get_bytes(img.storage_path), filename=img.filename or "")
                except Exception:
                    report = {"reject": True, "reasons": ["Could not read this file."], "quality": 0, "phash": None}
                meta.update({k: v for k, v in report.items() if k != "face_boxes"})
                meta["face_boxes"] = report.get("face_boxes") or []
                img.technical_metadata = meta
                img.quality_score = float(report.get("quality") or 0)
                img.width = report.get("width") or img.width
                img.height = report.get("height") or img.height
                img.cull_status = "rejected" if report.get("reject") else "active"
            records.append(
                {
                    "id": img.id,
                    "phash": (img.technical_metadata or {}).get("phash"),
                    "quality": img.quality_score or 0,
                    "reject": img.cull_status == "rejected",
                    "reasons": list((img.technical_metadata or {}).get("reasons") or []),
                }
            )
        group_duplicates(records)
        grouped = {row["id"]: row for row in records}
        for img in images:
            row = grouped.get(img.id) or {}
            meta = dict(img.technical_metadata or {})
            changed = False
            # Backfill dynamic visual scene analysis on already-uploaded images if missing.
            if meta.get("scene_features") is None and img.storage_path and storage_service.exists(img.storage_path):
                scene = analyze_scene_bytes(storage_service.get_bytes(img.storage_path), meta.get("face_boxes") or [])
                meta.update(scene)
                changed = True
            # Always sync canonical duplicate_of on BOTH keepers (None) and culled duplicates.
            new_dup = row.get("duplicate_of")
            if meta.get("duplicate_of") != new_dup:
                meta["duplicate_of"] = new_dup
                changed = True
            if row.get("cull") == "culled":
                img.cull_status = "culled"
                meta["reasons"] = row.get("reasons") or meta.get("reasons") or []
                changed = True
            elif row.get("cull") == "active" and img.cull_status == "culled":
                img.cull_status = "active"
            if changed:
                img.technical_metadata = meta

        idents = list(
            (await self._session.execute(select(IdentityRegistration).where(IdentityRegistration.album_id == album_id))).scalars()
        )
        by_role: dict[str, list[IdentityRegistration]] = {}
        for ident in idents:
            if ident.role_key:
                by_role.setdefault(ident.role_key, []).append(ident)

        await self._tag_faces(images, idents)

        def people_in(img: Image) -> set[str]:
            meta = img.technical_metadata or {}
            tagged = {str(i) for i in (meta.get("identity_ids") or [])}
            tagged |= {str(i) for i in (meta.get("face_identity_ids") or [])}
            # Only people the app tagged (face match or the user); never the file name.
            return tagged

        sheets = await self._sheets_slots.list_sheets_for_album_ordered(album_id)
        slot_rows = []
        locked: set[int] = set()
        for sheet in sheets:
            for slot in await self._sheets_slots.list_slots_for_sheet_ordered(sheet.id):
                slot_rows.append(slot)
                if slot.status == "MANUAL_OVERRIDE" and slot.image_id:
                    locked.add(slot.image_id)

        needs: list[SlotIn] = []
        slot_by_key: dict[str, Slot] = {}
        for order, slot in enumerate(slot_rows):
            if slot.id and slot.image_id in locked and slot.status == "MANUAL_OVERRIDE":
                continue
            ins = slot.instructions or {}
            rule = (
                await self._session.execute(select(SlotRule).where(SlotRule.slot_id == slot.id))
            ).scalar_one_or_none()
            required: set[str] = {str(i) for i in ((rule.must_include if rule else None) or [])}
            roles = set(ins.get("must_include_roles") or [])
            if rule and rule.must_include_roles:
                roles |= set(rule.must_include_roles)
            for role in roles:
                for ident in by_role.get(role, []):
                    required.add(str(ident.id))
            names = {}
            for ident in idents:
                label = decrypt_pii(ident.label) or ident.role_key or f"Person {ident.id}"
                names[str(ident.id)] = label
            min_c = int(ins.get("min_faces") or 0)
            max_c = int(ins.get("max_faces") if ins.get("max_faces") is not None else 99)
            if rule and rule.min_faces:
                min_c = max(min_c, int(rule.min_faces))
            if rule and rule.max_faces:
                max_c = int(rule.max_faces)
            width = float(slot.width_pct or 10)
            height = float(slot.height_pct or 10) or 1
            aspect = (width / height) * (28 / 15)
            needs.append(
                SlotIn(
                    id=str(slot.id),
                    required=required,
                    names=names,
                    roles=roles,
                    min_count=min_c,
                    max_count=max_c,
                    aspect=aspect,
                    optional=bool(ins.get("optional")),
                    shot_type=str(ins.get("shot_type") or ins.get("scene_type") or ""),
                    mask=ins.get("mask") if isinstance(ins.get("mask"), dict) else None,
                    chapter=str(ins.get("chapter") or ""),
                    content=str(ins.get("content_type") or ("detail" if ins.get("shot_type") == "detail" else "people")),
                    fold_u=_page_fold(float(slot.x_pct or 0), float(slot.width_pct or 0)),
                    order=order,
                    x_pct=float(slot.x_pct or 0),
                    y_pct=float(slot.y_pct or 0),
                    w_pct=width,
                    h_pct=float(slot.height_pct or 0),
                    compound_group=str(ins.get("compound_group") or ""),
                    compound_fill=str(ins.get("compound_fill") or ""),
                    compound_op=str(ins.get("compound_op") or "add"),
                    sheet=str(slot.sheet_id or ""),
                )
            )
            from .layer_info_fill import apply_layer_info, effective_info

            needs[-1] = apply_layer_info(needs[-1], effective_info(ins), by_role)
            slot_by_key[str(slot.id)] = slot

        from .layer_info_fill import photo_kind_for, photo_series, words_of

        role_by_id = {str(ident.id): (ident.role_key or "").lower() for ident in idents}
        place_by_id = {
            str(ident.id): f"{(ident.role_key or '')[6:]} {decrypt_pii(ident.label) or ''}".strip()
            for ident in idents
            if (ident.role_key or "").lower().startswith("place:")
        }

        def labels_of(meta: dict) -> list[str]:
            out: list[str] = []
            for key in ("scene_labels", "labels", "objects", "tags", "scene"):
                value = meta.get(key)
                for item in value if isinstance(value, list) else [value] if value else []:
                    label = item.get("label") if isinstance(item, dict) else item
                    if isinstance(label, str) and label:
                        out.append(label)
            return out

        photos = []
        for img in images:
            if img.id in locked:
                continue
            meta = img.technical_metadata or {}
            boxes = [tuple(b) for b in (meta.get("face_boxes") or []) if isinstance(b, (list, tuple)) and len(b) == 4]
            present = people_in(img)
            places = [place_by_id[i] for i in present if i in place_by_id]
            labels = labels_of(meta)
            series = photo_series({role_by_id.get(i, "") for i in present if i not in place_by_id}, places, labels, len(boxes))
            photos.append(
                PhotoIn(
                    id=str(img.id),
                    people={i for i in present if i not in place_by_id},
                    # Faces the recognizer saw but could not name still count as heads.
                    unregistered_faces=int(meta.get("unknown_faces") or 0),
                    face_boxes=boxes,
                    width=int(img.width or meta.get("width") or 1),
                    height=int(img.height or meta.get("height") or 1),
                    quality=float(img.quality_score or 0),
                    culled=img.cull_status in ("culled", "rejected"),
                    low_res=bool(meta.get("low_res")),
                    eyes_closed=bool(meta.get("eyes_closed")),
                    shot_type=photo_kind_for(series, len(boxes)),
                    chapter="",
                    taken_at=str(meta.get("taken_at") or ""),
                    series=series,
                    words=words_of(" ".join(places + labels)),
                    group=str((grouped.get(img.id) or {}).get("duplicate_of") or img.id),
                    visual_sig=list(meta.get("visual_sig") or []),
                    sharpness=float(meta.get("sharpness") or 0.0),
                )
            )
        names = {
            str(ident.id): (decrypt_pii(ident.label) or ident.role_key or f"Person {ident.id}")
            for ident in idents
        }
        switched = await self._switch_to_full_cover(album_id, by_role, names, photos)
        if switched:
            needs, slot_by_key = await self._needs_for_album(album_id, by_role, idents)
        needs, compound_members = fuse_compound_groups(needs)
        from .fill_assign import offer_spare_frames

        photos = offer_spare_frames(needs, photos, {str(i.id) for i in images if i.cull_status == "rejected"})
        placements = assign(needs, photos)
        spare_ids = {p.id for p in photos if p.spare}
        spare_used = {p.photo_id for p in placements if p.photo_id in spare_ids}
        for img in images:
            if str(img.id) in spare_used:
                # Placed as a second frame: it is in the album now, so it is not set aside.
                img.cull_status = "active"
                meta = dict(img.technical_metadata or {})
                meta["spare_frame"] = True
                img.technical_metadata = meta
        note = ""
        for place in placements:
            slot = slot_by_key.get(place.slot_id)
            if not slot:
                continue
            ins = dict(slot.instructions or {})
            ins["fill"] = {"match": place.match, "missing": place.missing, "warning": place.warning}
            need = next((n for n in needs if n.id == place.slot_id), None)
            if need and need.edit:
                from .layer_info_fill import EDIT_PARAMS, edit_ops

                # Edit from the slot layer info, applied by render_engine.apply_ops at render.
                ins["fill"]["placing"] = need.placing
                ins["fill"]["series"] = need.series
                ins["edit"] = {"preset": need.edit, "ops": edit_ops(need.edit)}
                # The page renderers read slot.edit_params; keep a user's own edit.
                if not slot.edit_params and need.edit in EDIT_PARAMS:
                    slot.edit_params = dict(EDIT_PARAMS[need.edit])
            if need and need.compound_group:
                ins["mask"] = need.mask
                slot.x_pct, slot.y_pct = need.x_pct, need.y_pct
                slot.width_pct, slot.height_pct = need.w_pct, need.h_pct
                for member_id in compound_members.get(place.slot_id, []):
                    member = slot_by_key.get(member_id)
                    if member:
                        member.image_id = None
                        member.status = "HIDDEN"
            slot.instructions = ins
            if place.photo_id:
                slot.image_id = int(place.photo_id)
                slot.status = "PARTIAL" if place.match == "partial" else "AUTO_FILLED"
                img = next(i for i in images if str(i.id) == place.photo_id)
                meta = img.technical_metadata or {}
                boxes = [tuple(b) for b in (meta.get("face_boxes") or [])]
                need = next(n for n in needs if n.id == place.slot_id)
                from .fill_assign import fill_crop

                crop = fill_crop(int(img.width or 1), int(img.height or 1), boxes, need.aspect, need.mask)
                x, y, w, h = crop
                slot.crop_data = {
                    "x": round(x / img.width * 100, 3),
                    "y": round(y / img.height * 100, 3),
                    "width": round(w / img.width * 100, 3),
                    "height": round(h / img.height * 100, 3),
                }
            else:
                slot.image_id = None
                slot.crop_data = None
                slot.status = "HIDDEN" if place.match == "hidden" else "EMPTY"
            if place.warning and "smaller template" in place.warning:
                note = place.warning
        await self._session.commit()
        return note or "Auto-fill finished. Each photo is used once."

    async def trigger_render(self, album_id: int) -> int:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        job = RenderJob(album_id=album_id, status="QUEUED")
        await self._render_jobs.add(job)
        await self._render_jobs.commit()
        await self._render_jobs.refresh(job)
        album.status = "RENDER_RUNNING"
        await self._albums.commit()
        if _broker_up():
            try:
                celery_app.send_task("render_album_task", args=[album_id, job.id], queue="render")
                return job.id
            except Exception:
                pass
        import asyncio
        from .studio_jobs import render_album_pdf

        asyncio.create_task(render_album_pdf(album_id, job.id))
        return job.id

    async def list_render_jobs(self, album_id: int) -> list[RenderJob]:
        return await self._render_jobs.list_by_album_desc(album_id)

    async def dashboard_in_progress(self, user_id: int) -> list[DashboardAlbumSummary]:
        # AUTO_FILLED must appear here: it is post-fill but pre-READY, so
        # omitting it drops albums from the dashboard after generate.
        statuses = (
            "CONFIGURING",
            "CONFIGURING_TEMPLATE_SELECTED",
            "READY_FOR_AUTO_FILL",
            "AUTO_FILL_RUNNING",
            "AUTO_FILLED",  # show after generate so dashboard isn't empty
            "RENDER_RUNNING",
            "QUEUED",
            "PROCESSING",
        )
        albums = await self._albums.list_by_statuses(statuses, user_id)
        return [
            DashboardAlbumSummary(
                id=a.id,
                title=a.title or "Untitled",
                status=a.status,
                event_type_id=a.event_type_id,
                sheet_count=a.sheet_count,
                created_at=a.created_at,
                progress_message=_progress_message(a.status),
            )
            for a in albums
        ]

    async def dashboard_completed(self, user_id: int) -> list[DashboardAlbumSummary]:
        albums = await self._albums.list_by_status("READY", user_id)
        out: list[DashboardAlbumSummary] = []
        for a in albums:
            job = await self._render_jobs.latest_completed_for_album(a.id)
            out.append(
                DashboardAlbumSummary(
                    id=a.id,
                    title=a.title or "Untitled",
                    status=a.status,
                    event_type_id=a.event_type_id,
                    sheet_count=a.sheet_count,
                    created_at=a.created_at,
                    output_pdf_url=job.output_pdf_url if job else None,
                    render_job_id=job.id if job else None,
                )
            )
        return out

    async def dashboard_failed(self, user_id: int) -> list[DashboardAlbumSummary]:
        albums = await self._albums.list_by_status("FAILED", user_id)
        return [
            DashboardAlbumSummary(
                id=a.id,
                title=a.title or "Untitled",
                status=a.status,
                event_type_id=a.event_type_id,
                sheet_count=a.sheet_count,
                created_at=a.created_at,
            )
            for a in albums
        ]

    async def export_album_pdf_message(self, album_id: int) -> str:
        try:
            return await export_service.render_album_pdf(album_id, self._export_repo)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    async def match_slots(self, album_id: int) -> str:
        match_repo = SqlAlchemySlotMatchingRepository(self._session)
        return await slot_matching_service.match_slots(album_id, match_repo)


_IDENTITY_CACHE: dict[tuple, object] = {}


def _identity_vector_for_keys(keys: tuple):
    """ArcFace vector of a registered person from their stored face photo(s), cached per process."""
    from . import face_identity

    cache_key = (face_identity.MODEL_VERSION, keys)
    if cache_key not in _IDENTITY_CACHE:
        samples = []
        for key in keys:
            try:
                samples.append(storage_service.get_bytes(key))
            except Exception:
                continue
        _IDENTITY_CACHE[cache_key] = face_identity.identity_vector_from_bytes(samples) if samples else None
    return _IDENTITY_CACHE[cache_key]
