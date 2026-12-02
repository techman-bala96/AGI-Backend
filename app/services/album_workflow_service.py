"""Album lifecycle beyond CRUD: template selection, identities, render, dashboard (repository-backed)."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import HTTPException

from ..core.pii_encryption import decrypt_pii, encrypt_pii
from ..models.models import (
    IdentityRegistration,
    RenderJob,
    Sheet,
    Slot,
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
from ..services.export import export_service
from ..services.identity_samples import finalize_identity_from_sample_keys
from ..services.matching import slot_matching_service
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

    async def select_atu_template(self, album_id: int, payload: SelectTemplateRequest) -> dict[str, Any]:
        album = await self._albums.get_by_id(album_id)
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        if not payload.template_id.startswith("atu:"):
            raise HTTPException(status_code=400, detail="Only ATU templates are supported in this flow")
        atu_template_id = payload.template_id.split("atu:", 1)[1].strip()
        if not atu_template_id:
            raise HTTPException(status_code=400, detail="Invalid ATU template id")
        try:
            atu_template = await asyncio.to_thread(atu_get_template, atu_template_id)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to fetch ATU template: {exc}") from exc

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
            frames.append(
                {
                    "slot_id": slot.get("slot_name", f"slot_{idx}"),
                    "x_pct": x_pct,
                    "y_pct": y_pct,
                    "w_pct": w_pct,
                    "h_pct": h_pct,
                    "z_index": int(slot.get("z_index", idx)),
                    "instructions": {"text": instruction_text} if instruction_text else {},
                }
            )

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
                "sheets": [{"sheet_index": 0, "frames": frames}],
            },
            version="psd-blueprint-v1",
            is_public=True,
            owner_id=album.user_id,
        )
        await self._templates.add_template(template)
        await self._templates.flush()
        await self._templates.add_template_sheet(
            TemplateSheet(
                template_id=template.id,
                sheet_index=0,
                layout_json={"frames": frames},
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
                slot = Slot(
                    sheet_id=sheet.id,
                    slot_id_in_layout=slot_id_str,
                    x_pct=float(frame.get("x_pct", 0)),
                    y_pct=float(frame.get("y_pct", 0)),
                    width_pct=float(frame.get("w_pct", frame.get("width_pct", 100))),
                    height_pct=float(frame.get("h_pct", frame.get("height_pct", 100))),
                    z_index=int(frame.get("z_index", j)),
                    instructions=frame.get("instructions"),
                )
                await self._sheets_slots.add_slot(slot)
        await self._albums.commit()
        return {"message": "Template selected", "album_id": album_id, "template_id": template.id}

    async def create_identity(self, album_id: int, label: str):
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        ident = IdentityRegistration(
            album_id=album_id,
            label=encrypt_pii(label) or label or "Unnamed",
            face_embeddings_avg=None,
            sample_image_ids=[],
        )
        await self._identities.add(ident)
        await self._identities.commit()
        await self._identities.refresh(ident)
        return ident, label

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
        album.status = "AUTO_FILL_RUNNING"
        await self._albums.commit()
        celery_app.send_task("auto_fill_album", args=[album_id], queue="auto-fill")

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
