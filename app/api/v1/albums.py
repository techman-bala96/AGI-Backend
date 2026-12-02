"""
Albums API — HTTP only; AlbumCrudService + AlbumWorkflowService own use-cases (SOLID layers).
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ...api.deps import CurrentUserOptional, get_album_crud_service, get_album_workflow_service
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
        default=None, description="traditional | candid style family"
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
    service: AlbumCrudService = Depends(get_album_crud_service),
):
    try:
        return await service.list_available_templates(
            album_id,
            style_family=style_family,
            style_type=style_type,
            sheet_size=sheet_size,
            resolution_dpi=resolution_dpi,
            bit_depth=bit_depth,
            color_mode=color_mode,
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


class IdentityResponse(BaseModel):
    id: int
    album_id: int
    label: str
    has_centroid: bool
    sample_image_ids: Optional[list] = None


class SampleUploadUrlRequest(BaseModel):
    filename: str


class SampleUploadUrlResponse(BaseModel):
    upload_url: str
    key: str


class FinalizeFromSamplesRequest(BaseModel):
    sample_keys: List[str]


@router.post("/{album_id}/identities", response_model=IdentityResponse)
async def create_identity(
    album_id: int,
    payload: IdentityCreate,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    ident, label = await svc.create_identity(album_id, payload.label)
    return IdentityResponse(
        id=ident.id,
        album_id=ident.album_id,
        label=decrypt_pii(ident.label) or label,
        has_centroid=ident.face_embeddings_avg is not None,
        sample_image_ids=ident.sample_image_ids,
    )


@router.get("/{album_id}/identities", response_model=List[IdentityResponse])
async def list_identities(
    album_id: int,
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    items = await svc.list_identities(album_id)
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
    await svc.trigger_auto_fill(album_id)
    return {"message": "Auto-fill started", "album_id": album_id}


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
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_in_progress()


@router.get("/dashboard/completed", response_model=list[DashboardAlbumSummary])
async def dashboard_completed(
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_completed()


@router.get("/dashboard/failed", response_model=list[DashboardAlbumSummary])
async def dashboard_failed(
    svc: AlbumWorkflowService = Depends(get_album_workflow_service),
):
    return await svc.dashboard_failed()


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
    celery_app.send_task("batch_process_album", args=[album_id])
    return {"message": "Batch processing started"}
