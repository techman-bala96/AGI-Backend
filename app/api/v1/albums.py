"""
Albums API: Page 1 (create/config), Page 3 (select template), Page 4 (background),
Page 7 (auto-fill), Page 9 (render), Page 10 (dashboard).
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...db.session import get_db
from ...models.models import (
    Album, Sheet, Slot, Template, TemplateSheet,
    EventType, RenderJob, IdentityRegistration,
)
from ...core.pii_encryption import encrypt_pii, decrypt_pii
from ...services.storage import storage_service
from ...services.identity_samples import finalize_identity_from_sample_keys
from pydantic import BaseModel
from typing import List, Optional
from ...schemas.album import (
    AlbumCreate, AlbumResponse, AlbumUpdate,
    BackgroundConfigUpdate,
    AvailableTemplateResponse, SelectTemplateRequest,
    DashboardAlbumSummary,
)
from ...services.matching import slot_matching_service
from ...worker import celery_app
from ...api.deps import CurrentUserOptional

router = APIRouter()


# ----- Page 1: Event & Album Configuration -----
@router.post("/", response_model=AlbumResponse)
async def create_album(
    album_in: AlbumCreate,
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUserOptional = None,
):
    db_album = Album(
        title=album_in.title,
        event_type_id=album_in.event_type_id,
        orientation=album_in.orientation,
        bit_depth=album_in.bit_depth,
        sheet_count=album_in.sheet_count,
        album_size=album_in.album_size,
        status="CONFIGURING",
        user_id=current_user.id if current_user else None,
    )
    db.add(db_album)
    await db.commit()
    await db.refresh(db_album)
    return db_album


@router.get("/{album_id}", response_model=AlbumResponse)
async def get_album(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Album).where(Album.id == album_id))
    db_album = result.scalar_one_or_none()
    if not db_album:
        raise HTTPException(status_code=404, detail="Album not found")
    return db_album


@router.patch("/{album_id}", response_model=AlbumResponse)
async def update_album(
    album_id: int,
    payload: AlbumUpdate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(album, k, v)
    await db.commit()
    await db.refresh(album)
    return album


# ----- Page 3: User Template Selection -----
@router.get("/{album_id}/available-templates", response_model=list[AvailableTemplateResponse])
async def get_available_templates(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    q = (
        select(Template)
        .where(Template.event_type_id == album.event_type_id)
        .where(Template.orientation == album.orientation)
        .where(Template.min_sheets <= album.sheet_count)
        .where(Template.max_sheets >= album.sheet_count)
        .where(Template.is_public == True)
    )
    res = await db.execute(q)
    templates = res.scalars().all()
    return [
        AvailableTemplateResponse(
            id=t.id,
            preview_image_url=t.preview_image_url,
            min_sheets=t.min_sheets,
            max_sheets=t.max_sheets,
            orientation=t.orientation,
            version=t.version or "1.0",
            style_tags=t.template_json.get("style_tags", []) if t.template_json else None,
        )
        for t in templates
    ]


@router.post("/{album_id}/select-template")
async def select_template(
    album_id: int,
    payload: SelectTemplateRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    tpl_result = await db.execute(select(Template).where(Template.id == payload.template_id))
    template = tpl_result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.min_sheets > album.sheet_count or template.max_sheets < album.sheet_count:
        raise HTTPException(status_code=400, detail="Template sheet count does not match album")
    album.template_id = template.id
    album.status = "CONFIGURING_TEMPLATE_SELECTED"
    # Create Sheet and Slot rows from template
    sheets_def = await db.execute(
        select(TemplateSheet)
        .where(TemplateSheet.template_id == template.id)
        .order_by(TemplateSheet.sheet_index)
    )
    template_sheets = sheets_def.scalars().all()
    for i, ts in enumerate(template_sheets[: album.sheet_count]):
        sheet = Sheet(
            album_id=album_id,
            order=ts.sheet_index,
            layout_json=ts.layout_json,
        )
        db.add(sheet)
        await db.flush()
        frames = (ts.layout_json or {}).get("frames", []) if isinstance(ts.layout_json, dict) else []
        if not frames and isinstance(ts.layout_json, list):
            frames = ts.layout_json
        for j, frame in enumerate(frames):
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
            db.add(slot)
    await db.commit()
    return {"message": "Template selected", "album_id": album_id, "template_id": template.id}


# ----- Page 5: Identity from sample photos (before upload) -----
class IdentityCreate(BaseModel):
    label: str  # e.g. "Groom", "Bride"

class IdentityResponse(BaseModel):
    id: int
    album_id: int
    label: str
    has_centroid: bool
    sample_image_ids: Optional[list] = None

class SampleUploadUrlRequest(BaseModel):
    filename: str  # e.g. "photo.jpg"

class SampleUploadUrlResponse(BaseModel):
    upload_url: str
    key: str

class FinalizeFromSamplesRequest(BaseModel):
    sample_keys: List[str]  # S3 keys returned from sample-upload-url

@router.post("/{album_id}/identities", response_model=IdentityResponse)
async def create_identity(
    album_id: int,
    payload: IdentityCreate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Album not found")
    ident = IdentityRegistration(
        album_id=album_id,
        label=encrypt_pii(payload.label) or payload.label or "Unnamed",
        face_embeddings_avg=None,
        sample_image_ids=[],
    )
    db.add(ident)
    await db.commit()
    await db.refresh(ident)
    return IdentityResponse(
        id=ident.id,
        album_id=ident.album_id,
        label=decrypt_pii(ident.label) or payload.label,
        has_centroid=ident.face_embeddings_avg is not None,
        sample_image_ids=ident.sample_image_ids,
    )

@router.get("/{album_id}/identities", response_model=List[IdentityResponse])
async def list_identities(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(IdentityRegistration).where(IdentityRegistration.album_id == album_id)
    )
    items = result.scalars().all()
    return [
        IdentityResponse(
            id=i.id,
            album_id=i.album_id,
            label=decrypt_pii(i.label) or "",
            has_centroid=i.face_embeddings_avg is not None,
            sample_image_ids=i.sample_image_ids,
        )
        for i in items
    ]

@router.post("/{album_id}/identities/{identity_id}/sample-upload-url", response_model=SampleUploadUrlResponse)
async def get_identity_sample_upload_url(
    album_id: int,
    identity_id: int,
    payload: SampleUploadUrlRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(IdentityRegistration).where(
            IdentityRegistration.id == identity_id,
            IdentityRegistration.album_id == album_id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Identity not found")
    ext = payload.filename.split(".")[-1].lower() if "." in payload.filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp"):
        ext = "jpg"
    import uuid
    key = storage_service.key_identity_sample(album_id, identity_id, str(uuid.uuid4()), ext)
    url = storage_service.get_presigned_upload_url(key, content_type=f"image/{ext}", expires_in=3600)
    return SampleUploadUrlResponse(upload_url=url, key=key)

@router.post("/{album_id}/identities/{identity_id}/finalize-from-samples")
async def finalize_identity_from_samples(
    album_id: int,
    identity_id: int,
    payload: FinalizeFromSamplesRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(IdentityRegistration).where(
            IdentityRegistration.id == identity_id,
            IdentityRegistration.album_id == album_id,
        )
    )
    ident = result.scalar_one_or_none()
    if not ident:
        raise HTTPException(status_code=404, detail="Identity not found")
    centroid, err = await finalize_identity_from_sample_keys(identity_id, album_id, payload.sample_keys)
    if err:
        raise HTTPException(status_code=400, detail=err)
    ident.face_embeddings_avg = centroid
    ident.sample_image_ids = payload.sample_keys
    await db.commit()
    return {"message": "Identity finalized from samples", "identity_id": identity_id}


# ----- Page 4: Background & Color Configuration -----
@router.post("/{album_id}/background-config")
async def set_background_config(
    album_id: int,
    payload: BackgroundConfigUpdate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    album.background_config = {
        "global_default_rgb": payload.global_default_rgb,
        "global_default_hex": payload.global_default_hex,
        "per_sheet_overrides": payload.per_sheet_overrides,
    }
    await db.commit()
    return {"message": "Background config updated"}


# ----- Page 7: Auto-Fill Engine -----
@router.post("/{album_id}/auto-fill")
async def trigger_auto_fill(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    album.status = "AUTO_FILL_RUNNING"
    await db.commit()
    celery_app.send_task("auto_fill_album", args=[album_id], queue="auto-fill")
    return {"message": "Auto-fill started", "album_id": album_id}


# ----- Page 9: Render & Export -----
@router.post("/{album_id}/render")
async def trigger_render(album_id: int, db: AsyncSession = Depends(get_db)):
    from ...models.models import RenderJob
    from datetime import datetime
    result = await db.execute(select(Album).where(Album.id == album_id))
    album = result.scalar_one_or_none()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    job = RenderJob(album_id=album_id, status="QUEUED")
    db.add(job)
    await db.commit()
    await db.refresh(job)
    album.status = "RENDER_RUNNING"
    await db.commit()
    celery_app.send_task("render_album_task", args=[album_id, job.id], queue="render")
    return {"message": "Render queued", "job_id": job.id, "album_id": album_id}


@router.get("/{album_id}/render-jobs", response_model=list)
async def list_render_jobs(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RenderJob).where(RenderJob.album_id == album_id).order_by(RenderJob.created_at.desc())
    )
    jobs = result.scalars().all()
    return [
        {
            "id": j.id,
            "status": j.status,
            "error_message": j.error_message,
            "output_pdf_url": j.output_pdf_url,
            "output_tiff_urls": j.output_tiff_urls,
            "started_at": j.started_at,
            "finished_at": j.finished_at,
        }
        for j in jobs
    ]


# ----- Page 10: Dashboard -----
@router.get("/dashboard/in-progress", response_model=list[DashboardAlbumSummary])
async def dashboard_in_progress(db: AsyncSession = Depends(get_db)):
    statuses = (
        "CONFIGURING",
        "CONFIGURING_TEMPLATE_SELECTED",
        "READY_FOR_AUTO_FILL",
        "AUTO_FILL_RUNNING",
        "RENDER_RUNNING",
        "QUEUED",
        "PROCESSING",
    )
    result = await db.execute(
        select(Album).where(Album.status.in_(statuses)).order_by(Album.updated_at.desc())
    )
    albums = result.scalars().all()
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


@router.get("/dashboard/completed", response_model=list[DashboardAlbumSummary])
async def dashboard_completed(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Album).where(Album.status == "READY").order_by(Album.updated_at.desc())
    )
    albums = result.scalars().all()
    out = []
    for a in albums:
        jr = await db.execute(
            select(RenderJob)
            .where(RenderJob.album_id == a.id, RenderJob.status == "COMPLETED")
            .order_by(RenderJob.finished_at.desc())
            .limit(1)
        )
        job = jr.scalar_one_or_none()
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


@router.get("/dashboard/failed", response_model=list[DashboardAlbumSummary])
async def dashboard_failed(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Album).where(Album.status == "FAILED").order_by(Album.updated_at.desc())
    )
    albums = result.scalars().all()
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


def _progress_message(status: str) -> str:
    m = {
        "CONFIGURING": "Configure album",
        "CONFIGURING_TEMPLATE_SELECTED": "Select template",
        "READY_FOR_AUTO_FILL": "Ready for auto-fill",
        "AUTO_FILL_RUNNING": "Auto-filling slots...",
        "AUTO_FILLED": "Edit in Pro Editor",
        "RENDER_RUNNING": "Rendering...",
        "READY": "Completed",
        "FAILED": "Failed",
        "QUEUED": "Queued",
        "PROCESSING": "Processing...",
    }
    return m.get(status, status)


# ----- Legacy / compatibility -----
@router.post("/{album_id}/export")
async def export_album(album_id: int, db: AsyncSession = Depends(get_db)):
    """Legacy: synchronous export. Prefer POST /albums/{id}/render for async render job."""
    from ...services.export import export_service
    result = await export_service.render_album_pdf(album_id, db)
    return {"message": result}


@router.post("/{album_id}/match")
async def match_album_slots(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await slot_matching_service.match_slots(album_id, db)
    return {"message": result}


@router.post("/{album_id}/batch")
async def trigger_batch_processing(album_id: int):
    celery_app.send_task("batch_process_album", args=[album_id])
    return {"message": "Batch processing started"}
