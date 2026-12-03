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
from ..services.identity_samples import finalize_identity_from_sample_keys
from ..services.matching import slot_matching_service
from ..services.slot_brief import build_slot_instructions, rule_fields_from_instructions
from ..services.storage import storage_service
from ..repositories.slot_matching_repository import SqlAlchemySlotMatchingRepository
from ..worker import celery_app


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

    @staticmethod
    def _frames_from_atu(atu_template: dict) -> list[dict]:
        canvas_w = float(atu_template.get("canvas_width") or 1)
        canvas_h = float(atu_template.get("canvas_height") or 1)
        raw_slots = atu_template.get("slots") or []
        frames: list[dict] = []
        for idx, slot in enumerate(raw_slots):
            bbox = slot.get("bbox") or {}
            bbox_norm = slot.get("bbox_norm") or {}
            x_pct = float(bbox_norm.get("x", (float(bbox.get("x", 0)) / canvas_w))) * 100.0
            y_pct = float(bbox_norm.get("y", (float(bbox.get("y", 0)) / canvas_h))) * 100.0
            w_pct = float(bbox_norm.get("w", (float(bbox.get("w", 0)) / canvas_w))) * 100.0
            h_pct = float(bbox_norm.get("h", (float(bbox.get("h", 0)) / canvas_h))) * 100.0
            instruction_text = slot.get("instruction_text")
            slot_name = slot.get("slot_name", f"slot_{idx}")
            raw_brief = slot.get("slot_brief")
            if isinstance(raw_brief, dict):
                slot_brief = raw_brief
            elif raw_brief is None:
                slot_brief = None
            else:
                # Pydantic model dumped oddly
                slot_brief = getattr(raw_brief, "model_dump", lambda: None)()
            instructions = build_slot_instructions(
                instruction_text=instruction_text,
                slot_brief=slot_brief,
                slot_name=slot_name,
            )
            frames.append(
                {
                    "slot_id": slot_name,
                    "x_pct": x_pct,
                    "y_pct": y_pct,
                    "w_pct": w_pct,
                    "h_pct": h_pct,
                    "z_index": int(slot.get("z_index", idx)),
                    "instructions": instructions,
                }
            )
        return frames

    async def select_atu_template(self, album_id: int, payload: SelectTemplateRequest) -> dict[str, Any]:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        if payload.template_id.startswith("set:"):
            return await self._select_admin_set(album, payload.template_id.split("set:", 1)[1].strip())
        if not payload.template_id.startswith("atu:"):
            raise HTTPException(status_code=400, detail="Template id must be atu:<id> or set:<id>")
        atu_template_id = payload.template_id.split("atu:", 1)[1].strip()
        if not atu_template_id:
            raise HTTPException(status_code=400, detail="Invalid ATU template id")
        try:
            atu_template = await asyncio.to_thread(atu_get_template, atu_template_id)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to fetch ATU template: {exc}") from exc

        frames = self._frames_from_atu(atu_template)
        sheets_json = [{"sheet_index": 0, "frames": frames}]
        library = library_cell(atu_template)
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
                album.sheet_count = len(order)
                details = []
                for ix in order:
                    detail = atu_template if by_index.get(ix) == atu_template_id else await asyncio.to_thread(atu_get_template, by_index[ix])
                    details.append((ix, detail))
                sheets_json = [
                    {"sheet_index": k, "engine_index": ix, "frames": self._frames_from_atu(detail)}
                    for k, (ix, detail) in enumerate(details)
                ]
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to build the spread plan: {exc}") from exc
        template = Template(
            event_type_id=album.event_type_id,
            orientation=album.orientation,
            sheet_size=album.album_size,
            min_sheets=1,
            max_sheets=999,
            preview_image_url=atu_template.get("preview_url"),
            template_json={
                "source": "ATU",
                "atu_template_id": atu_template_id,
                "style_tags": [atu_template.get("style_type")] if atu_template.get("style_type") else [],
                "sheets": sheets_json,
                **({"library": library} if library else {}),
            },
            version="psd-blueprint-v1",
            is_public=True,
            owner_id=album.user_id,
        )
        await self._templates.add_template(template)
        await self._templates.flush()
        for sj in sheets_json:
            await self._templates.add_template_sheet(
                TemplateSheet(
                    template_id=template.id,
                    sheet_index=sj["sheet_index"],
                    layout_json={"frames": sj["frames"], **({"engine_index": sj["engine_index"]} if "engine_index" in sj else {})},
                )
            )
        album.template_id = template.id
        album.status = "CONFIGURING_TEMPLATE_SELECTED"
        template_sheets = await self._templates.list_sheets_ordered(template.id)
        if not template_sheets:
            raise HTTPException(status_code=400, detail="Template has no sheet definitions")
        for i in range(album.sheet_count):
            ts = template_sheets[i % len(template_sheets)]
            sheet = Sheet(album_id=album_id, order=i, layout_json=ts.layout_json)
            await self._sheets_slots.add_sheet(sheet)
            await self._sheets_slots.flush()
            fr = (ts.layout_json or {}).get("frames", []) if isinstance(ts.layout_json, dict) else []
            if not fr and isinstance(ts.layout_json, list):
                fr = ts.layout_json
            for j, frame in enumerate(fr):
                slot_id_str = frame.get("slot_id", f"slot_{j}")
                instructions = frame.get("instructions") or {}
                slot = Slot(
                    sheet_id=sheet.id,
                    slot_id_in_layout=slot_id_str,
                    x_pct=float(frame.get("x_pct", 0)),
                    y_pct=float(frame.get("y_pct", 0)),
                    width_pct=float(frame.get("w_pct", frame.get("width_pct", 100))),
                    height_pct=float(frame.get("h_pct", frame.get("height_pct", 100))),
                    z_index=int(frame.get("z_index", j)),
                    instructions=instructions,
                )
                await self._sheets_slots.add_slot(slot)
                await self._sheets_slots.flush()
                # Seed SlotRule from ATU slot_brief (roles resolved later after Faces step)
                fields = rule_fields_from_instructions(instructions)
                rule = SlotRule(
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
                self._session.add(rule)
        await self._albums.commit()
        return {"message": "Template selected", "album_id": album_id, "template_id": template.id}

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
        await self._session.refresh(row, attribute_names=["files"])
        accepted = [item for item in (row.files or []) if item.status == "accepted" and item.blueprint]
        if not accepted:
            raise HTTPException(status_code=409, detail="Template set has no accepted PSD")
        from .template_set_service import frames_from_blueprint

        sheets_payload = []
        for index, item in enumerate(sorted(accepted, key=lambda file: file.sort_order or 0)):
            sheets_payload.append({"sheet_index": index, "frames": frames_from_blueprint(item.blueprint or {})})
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

    async def trigger_auto_fill(self, album_id: int) -> None:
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
        album.status = "AUTO_FILL_RUNNING"
        await self._albums.commit()
        try:
            celery_app.send_task("auto_fill_album", args=[album_id], queue="auto-fill")
        except Exception:
            from fastapi import HTTPException

            from ..worker import _auto_fill_async

            try:
                await _auto_fill_async(album_id)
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
                raise HTTPException(status_code=500, detail="Auto-fill could not place every photo. The spreads stay editable.")

    async def trigger_render(self, album_id: int) -> int:
        from datetime import datetime

        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        job = RenderJob(album_id=album_id, status="QUEUED")
        await self._render_jobs.add(job)
        await self._render_jobs.commit()
        await self._render_jobs.refresh(job)
        album.status = "RENDER_RUNNING"
        await self._albums.commit()
        celery_app.send_task("render_album_task", args=[album_id, job.id], queue="render")
        return job.id

    async def list_render_jobs(self, album_id: int) -> list[RenderJob]:
        return await self._render_jobs.list_by_album_desc(album_id)

    async def dashboard_in_progress(self) -> list[DashboardAlbumSummary]:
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
        albums = await self._albums.list_by_statuses(statuses)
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

    async def dashboard_completed(self) -> list[DashboardAlbumSummary]:
        albums = await self._albums.list_by_status("READY")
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

    async def dashboard_failed(self) -> list[DashboardAlbumSummary]:
        albums = await self._albums.list_by_status("FAILED")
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
