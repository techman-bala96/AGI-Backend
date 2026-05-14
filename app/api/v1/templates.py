"""Templates API (in-app catalog) — delegates to TemplateCatalogService."""
from fastapi import APIRouter, Depends, File, UploadFile

from ...api.deps import RequireOwner, get_template_catalog_service
from ...schemas.album import TemplateCreate, TemplateResponse, TemplateSheetResponse
from ...services.template_catalog_service import TemplateCatalogService

router = APIRouter()


@router.post("/", response_model=TemplateResponse)
async def create_template(
    payload: TemplateCreate,
    current_user: RequireOwner,
    svc: TemplateCatalogService = Depends(get_template_catalog_service),
):
    return await svc.create(payload, current_user.id)


@router.get("/{template_id}", response_model=TemplateResponse)
async def get_template(
    template_id: int,
    svc: TemplateCatalogService = Depends(get_template_catalog_service),
):
    return await svc.get(template_id)


@router.get("/{template_id}/sheets", response_model=list[TemplateSheetResponse])
async def list_template_sheets(
    template_id: int,
    svc: TemplateCatalogService = Depends(get_template_catalog_service),
):
    return await svc.list_sheets(template_id)


@router.get("/", response_model=list[TemplateResponse])
async def list_templates(
    event_type_id: int | None = None,
    orientation: str | None = None,
    svc: TemplateCatalogService = Depends(get_template_catalog_service),
):
    return await svc.list_filtered(event_type_id, orientation)


@router.post("/import-image")
async def import_template_image(
    file: UploadFile = File(...),
    svc: TemplateCatalogService = Depends(get_template_catalog_service),
):
    return await svc.import_template_image(file)
