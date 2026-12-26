"""
Albums API — HTTP only; AlbumCrudService + AlbumWorkflowService own use-cases (SOLID layers).
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from ...api.deps import CurrentUser, CurrentUserOptional, get_album_crud_service, get_album_workflow_service
from ...core.pii_encryption import decrypt_pii
from ...schemas.album import (
    AlbumCreate,
    AlbumResponse,
    AlbumUpdate,
    AvailableTemplateResponse,
    BackgroundConfigUpdate,
    DashboardAlbumSummary,
    SelectTemplateRequest,
)
from ...services.album_crud_service import (
    AlbumCrudService,
    AlbumNotFoundError,
    AtuIntegrationError,
    EventTypeNotFoundError,
)
from ...db.session import get_db
from ...services.album_layer_info import get_album_slot_layer_info, save_album_slot_layer_info
from ...services.album_workflow_service import AlbumWorkflowService
from ...worker import celery_app

router = APIRouter()


@router.post("/", response_model=AlbumResponse)
async def create_album(
    album_in: AlbumCreate,
    current_user: CurrentUserOptional,
    service: AlbumCrudService = Depends(get_album_crud_service),
):
    return await service.create_album(album_in, current_user.id if current_user else None)


@router.get("/{album_id}", response_model=AlbumResponse)
async def get_album(
    album_id: int,
    service: AlbumCrudService = Depends(get_album_crud_service),
):
    db_album = await service.get_album(album_id)
    if not db_album:
        raise HTTPException(status_code=404, detail="Album not found")
    return db_album


@router.patch("/{album_id}", response_model=AlbumResponse)
async def update_album(
    album_id: int,
    payload: AlbumUpdate,
    service: AlbumCrudService = Depends(get_album_crud_service),
):
    album = await service.update_album(album_id, payload)
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    return album


@router.get("/{album_id}/available-templates", response_model=list[AvailableTemplateResponse])
async def get_available_templates(
    album_id: int,
    style_family: Optional[str] = Query(
        default=None,
        description="traditional | candid | traditional_candid (Traditional + Candid)",
    ),
    style_type: Optional[str] = Query(
        default=None, description="Exact ATU style_type when known"
    ),
    sheet_size: Optional[str] = Query(
        default=None, description="Sheet size e.g. 15x28 (overrides album.album_size)"
    ),
    resolution_dpi: Optional[int] = Query(default=None, description="Print resolution dpi"),
    bit_depth: Optional[int] = Query(default=None, description="Color bit depth 8|16|32"),
    color_mode: Optional[str] = Query(default=None, description="Color mode e.g. RGB"),
    orientation: Optional[str] = Query(default=None, description="LANDSCAPE | PORTRAIT"),
    include_slots: bool = Query(default=True, description="Attach per-slot catalog content"),
    service: AlbumCrudService = Depends(get_album_crud_service),
):
    try:
        return await service.list_available_templates(
            album_id,
            style_family=style_family,
            style_type=style_type,
            sheet_size=sheet_size,
            orientation=orientation,
            resolution_dpi=resolution_dpi,
            bit_depth=bit_depth,
            color_mode=color_mode,
            include_slots=include_slots,
        )
    except AlbumNotFoundError:
        raise HTTPException(status_code=404, detail="Album not found") from None
    except EventTypeNotFoundError:
        raise HTTPException(status_code=404, detail="Event type not found") from None
    except AtuIntegrationError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to load templates from ATU: {exc.message}",
        ) from exc


@router.post("/{album_id}/select-template")
async def select_template(
    album_id: int,
    payload: SelectTemplateRequest,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.select_atu_template(album_id, payload)


class IdentityCreate(BaseModel):
    label: str
    role_key: Optional[str] = None
    role_pack_role_id: Optional[int] = None
    group_key: Optional[str] = None
    side: Optional[str] = None
    related_to_id: Optional[int] = None


class IdentityUpdate(BaseModel):
    label: Optional[str] = None
    role_key: Optional[str] = None
    role_pack_role_id: Optional[int] = None
    group_key: Optional[str] = None
    side: Optional[str] = None
    related_to_id: Optional[int] = None
    crop_previews: Optional[list] = None


class IdentityResponse(BaseModel):
    id: int
    album_id: int
    label: str
    role_key: Optional[str] = None
    role_pack_role_id: Optional[int] = None
    group_key: Optional[str] = None
    side: Optional[str] = None
    related_to_id: Optional[int] = None
    has_centroid: bool
    sample_image_ids: Optional[list] = None
    crop_previews: Optional[list] = None
    has_photo: bool = False
    photo_preview: Optional[str] = None


class SampleUploadUrlRequest(BaseModel):
    filename: str


class SampleUploadUrlResponse(BaseModel):
    upload_url: str
    key: str


class FinalizeFromSamplesRequest(BaseModel):
    sample_keys: List[str]


def _identity_response(ident, label: str | None = None) -> IdentityResponse:
    return IdentityResponse(
        id=ident.id,
        album_id=ident.album_id,
        label=decrypt_pii(ident.label) or label or "",
        role_key=ident.role_key,
        role_pack_role_id=ident.role_pack_role_id,
        group_key=ident.group_key,
        side=ident.side,
        related_to_id=ident.related_to_id,
        has_centroid=ident.face_embeddings_avg is not None,
        sample_image_ids=ident.sample_image_ids,
        crop_previews=ident.crop_previews,
        has_photo=_reference_photo(ident) is not None,
        photo_preview=_reference_preview(ident),
    )


def _reference_photo(ident) -> dict | None:
    """The reference photo saved for an object or place, if there is one."""
    for item in ident.crop_previews or []:
        if isinstance(item, dict) and item.get("kind") == "reference_photo" and item.get("key"):
            return item
    return None


def _reference_preview(ident) -> str | None:
    item = _reference_photo(ident)
    return item.get("preview_url") if item else None


def _make_reference_preview(data: bytes) -> tuple[bytes, str]:
    """Upright JPEG copy of the photo plus a small thumbnail as a data URL."""
    import base64
    import io

    import cv2
    from PIL import Image as PILImage

    from ...services.face_detect import decode_photo

    image = decode_photo(data)
    if image is None:
        raise HTTPException(status_code=400, detail="This file is not a photo that can be read. Use a JPG or PNG.")
    rgb = PILImage.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    full = rgb.copy()
    full.thumbnail((1600, 1600))
    buf = io.BytesIO()
    full.save(buf, "JPEG", quality=88)
    thumb = rgb.copy()
    thumb.thumbnail((192, 192))
    tbuf = io.BytesIO()
    thumb.save(tbuf, "JPEG", quality=80)
    return buf.getvalue(), "data:image/jpeg;base64," + base64.b64encode(tbuf.getvalue()).decode("ascii")


@router.post("/{album_id}/identities", response_model=IdentityResponse)
async def create_identity(
    album_id: int,
    payload: IdentityCreate,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    ident, label = await svc.create_identity(
        album_id,
        payload.label,
        role_key=payload.role_key,
        role_pack_role_id=payload.role_pack_role_id,
        group_key=payload.group_key,
        side=payload.side,
        related_to_id=payload.related_to_id,
    )
    return _identity_response(ident, label)


@router.get("/{album_id}/identities", response_model=List[IdentityResponse])
async def list_identities(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    items = await svc.list_identities(album_id)
    return [_identity_response(i) for i in items]


@router.patch("/{album_id}/identities/{identity_id}", response_model=IdentityResponse)
async def update_identity(
    album_id: int,
    identity_id: int,
    payload: IdentityUpdate,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    ident = await svc.update_identity(
        album_id,
        identity_id,
        label=payload.label,
        role_key=payload.role_key,
        role_pack_role_id=payload.role_pack_role_id,
        group_key=payload.group_key,
        side=payload.side,
        related_to_id=payload.related_to_id,
        crop_previews=payload.crop_previews,
    )
    return _identity_response(ident)


@router.delete("/{album_id}/identities/{identity_id}")
async def delete_identity(
    album_id: int,
    identity_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Remove a registered person, object or place (for example after a mistyped name).

    Faces matched to it are unlinked, other people that point to it are cleared,
    and slot rules that list it drop it, so nothing keeps a dangling reference.
    """
    from sqlalchemy import delete as sql_delete
    from sqlalchemy import select, update

    from ...models.models import Face, IdentityRegistration, Sheet, Slot, SlotRule
    from ..album_access import owned_album

    await owned_album(db, album_id, current_user)
    ident = (
        await db.execute(
            select(IdentityRegistration).where(
                IdentityRegistration.id == identity_id,
                IdentityRegistration.album_id == album_id,
            )
        )
    ).scalar_one_or_none()
    if ident is None:
        raise HTTPException(status_code=404, detail="This person is not registered in this album")

    await db.execute(update(Face).where(Face.identity_id == identity_id).values(identity_id=None, confidence=None))
    await db.execute(
        update(IdentityRegistration)
        .where(IdentityRegistration.related_to_id == identity_id)
        .values(related_to_id=None)
    )
    slot_ids = (
        await db.execute(select(Slot.id).join(Sheet, Slot.sheet_id == Sheet.id).where(Sheet.album_id == album_id))
    ).scalars().all()
    if slot_ids:
        rules = (await db.execute(select(SlotRule).where(SlotRule.slot_id.in_(slot_ids)))).scalars().all()
        for rule in rules:
            for field in ("must_include", "must_not_include"):
                values = getattr(rule, field)
                if values and identity_id in values:
                    setattr(rule, field, [v for v in values if v != identity_id])
    ref = _reference_photo(ident)
    await db.execute(sql_delete(IdentityRegistration).where(IdentityRegistration.id == identity_id))
    await db.commit()
    if ref:
        _delete_stored(ref["key"])
    return {"message": "Registration removed", "identity_id": identity_id}


async def _owned_identity(db: AsyncSession, album_id: int, identity_id: int, current_user):
    from sqlalchemy import select

    from ...models.models import IdentityRegistration
    from ..album_access import owned_album

    await owned_album(db, album_id, current_user)
    ident = (
        await db.execute(
            select(IdentityRegistration).where(
                IdentityRegistration.id == identity_id,
                IdentityRegistration.album_id == album_id,
            )
        )
    ).scalar_one_or_none()
    if ident is None:
        raise HTTPException(status_code=404, detail="This item is not registered in this album")
    return ident


def _delete_stored(key: str) -> None:
    from ...services.storage import storage_service

    try:
        if storage_service.mode == "s3" and storage_service.s3 is not None:
            storage_service.s3.delete_object(Bucket=storage_service.bucket_name, Key=key)
        path = storage_service.local_path(key)
        if path is not None:
            path.unlink(missing_ok=True)
    except Exception:
        pass


@router.post("/{album_id}/identities/{identity_id}/photo", response_model=IdentityResponse)
async def upload_identity_photo(
    album_id: int,
    identity_id: int,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Save a reference photo for a registered object or place (stage, mandapam, decor, venue...).

    The photo is kept in storage; its key and a small thumbnail are recorded on the
    registration in the existing crop_previews JSON column, so no schema change is
    needed. Uploading again replaces the earlier photo. No face embedding is made.
    """
    import uuid

    from starlette.concurrency import run_in_threadpool

    from ...services.storage import storage_service

    ident = await _owned_identity(db, album_id, identity_id, current_user)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The photo is empty.")
    if len(data) > 40 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="This photo is too large. Use a photo under 40 MB.")
    jpeg, preview = await run_in_threadpool(_make_reference_preview, data)
    key = f"identity-samples/{album_id}/{identity_id}/reference-{uuid.uuid4().hex}.jpg"
    await run_in_threadpool(storage_service.put_bytes, jpeg, key, "image/jpeg")
    old = _reference_photo(ident)
    kept = [c for c in (ident.crop_previews or []) if not (isinstance(c, dict) and c.get("kind") == "reference_photo")]
    ident.crop_previews = kept + [{"kind": "reference_photo", "key": key, "preview_url": preview}]
    await db.commit()
    await db.refresh(ident)
    if old and old.get("key") and old.get("key") != key:
        _delete_stored(old["key"])
    return _identity_response(ident)


@router.get("/{album_id}/identities/{identity_id}/photo")
async def get_identity_photo(
    album_id: int,
    identity_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """The saved reference photo of a registered object or place."""
    from fastapi.responses import Response
    from starlette.concurrency import run_in_threadpool

    from ...services.storage import storage_service

    ident = await _owned_identity(db, album_id, identity_id, current_user)
    item = _reference_photo(ident)
    if item is None:
        raise HTTPException(status_code=404, detail="No photo saved for this item")
    try:
        data = await run_in_threadpool(storage_service.get_bytes, item["key"])
    except Exception:
        raise HTTPException(status_code=404, detail="The photo file is missing") from None
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.delete("/{album_id}/identities/{identity_id}/photo", response_model=IdentityResponse)
async def delete_identity_photo(
    album_id: int,
    identity_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Remove the reference photo of a registered object or place, keeping the registration."""
    ident = await _owned_identity(db, album_id, identity_id, current_user)
    old = _reference_photo(ident)
    if old is not None:
        ident.crop_previews = [c for c in (ident.crop_previews or []) if c is not old]
        await db.commit()
        await db.refresh(ident)
        _delete_stored(old["key"])
    return _identity_response(ident)


@router.get("/{album_id}/slot-briefing")
async def get_slot_briefing(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    """Pre-upload M2 briefing: instruction_text + slot_brief fields per slot."""
    return await svc.slot_briefing(album_id)


@router.get("/{album_id}/slots/{slot_id}/layer-info")
async def get_slot_layer_info(
    album_id: int,
    slot_id: int,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Template and album values of placing / rule / edit for one album slot."""
    return await get_album_slot_layer_info(db, current_user, album_id, slot_id)


@router.put("/{album_id}/slots/{slot_id}/layer-info")
async def put_slot_layer_info(
    album_id: int,
    slot_id: int,
    request: Request,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Change placing / rule / edit for this album only. Body: {placing, rule, edit} or {reset: true}."""
    body = await request.json()
    return await save_album_slot_layer_info(db, current_user, album_id, slot_id, body if isinstance(body, dict) else {})


@router.post("/{album_id}/sync-slot-rules")
async def sync_slot_rules(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    """Resolve pack role keys on slot rules to registered identity IDs."""
    return await svc.sync_slot_rules_from_identities(album_id)


@router.post(
    "/{album_id}/identities/{identity_id}/sample-upload-url",
    response_model=SampleUploadUrlResponse,
)
async def get_identity_sample_upload_url(
    album_id: int,
    identity_id: int,
    payload: SampleUploadUrlRequest,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    url, key = await svc.presigned_identity_sample_upload(album_id, identity_id, payload.filename)
    return SampleUploadUrlResponse(upload_url=url, key=key)


@router.post("/{album_id}/identities/{identity_id}/finalize-from-samples")
async def finalize_identity_from_samples(
    album_id: int,
    identity_id: int,
    payload: FinalizeFromSamplesRequest,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    await svc.finalize_identity_samples(album_id, identity_id, payload.sample_keys)
    return {"message": "Identity finalized from samples", "identity_id": identity_id}


@router.post("/{album_id}/background-config")
async def set_background_config(
    album_id: int,
    payload: BackgroundConfigUpdate,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    await svc.set_background_config(album_id, payload)
    return {"message": "Background config updated"}


@router.post("/{album_id}/auto-fill")
async def trigger_auto_fill(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    note = await svc.trigger_auto_fill(album_id)
    return {"message": note or "Auto-fill finished", "album_id": album_id}


@router.post("/{album_id}/render")
async def trigger_render(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    job_id = await svc.trigger_render(album_id)
    return {"message": "Render queued", "job_id": job_id, "album_id": album_id}


@router.get("/{album_id}/render-jobs", response_model=list)
async def list_render_jobs(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    jobs = await svc.list_render_jobs(album_id)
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


@router.get("/dashboard/in-progress", response_model=list[DashboardAlbumSummary])
async def dashboard_in_progress(
    current_user: CurrentUser,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_in_progress(current_user.id)


@router.get("/dashboard/completed", response_model=list[DashboardAlbumSummary])
async def dashboard_completed(
    current_user: CurrentUser,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_completed(current_user.id)


@router.get("/dashboard/failed", response_model=list[DashboardAlbumSummary])
async def dashboard_failed(
    current_user: CurrentUser,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_failed(current_user.id)


@router.post("/{album_id}/export")
async def export_album(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    result = await svc.export_album_pdf_message(album_id)
    return {"message": result}


@router.post("/{album_id}/match")
async def match_album_slots(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    result = await svc.match_slots(album_id)
    return {"message": result}


@router.post("/{album_id}/batch")
async def trigger_batch_processing(album_id: int):
    from ...core.broker import send_task_if_up

    if send_task_if_up("batch_process_album", [album_id]):
        return {"message": "Batch processing started"}
    return {"message": "Photos are analysed as they upload; no background batch is needed."}
