"""Published template sets for album generation. Drafts are not listed here."""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from ...api.deps import get_template_set_service
from ...schemas.template_set import TemplateSetResponse
from ...services.template_set_catalog import CategoryError, parse_category
from ...services.template_set_service import TemplateSetService

router = APIRouter()


@router.get("/", response_model=list[TemplateSetResponse])
async def list_published_template_sets(
    event: str = Query(..., description="Locked event slug"),
    look: str = Query(..., description="traditional | candid | traditional_candid"),
    orientation: str = Query(..., description="landscape | portrait"),
    size: str = Query(..., description="Sheet size, for example 15x28"),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    try:
        category = parse_category(event=event, look=look, orientation=orientation, size=size)
    except CategoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await svc.list_sets(
        event=category["event"],
        look=category["look"],
        orientation=category["orientation"],
        size=category["size"],
        status="published",
    )


@router.get("/{set_id}", response_model=TemplateSetResponse)
async def get_published_template_set(
    set_id: int,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.get(set_id, published_only=True)


@router.get("/{set_id}/templates/{file_id}/thumbnail")
async def published_thumbnail(
    set_id: int,
    file_id: int,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    path = await svc.thumbnail_path(set_id, file_id, published_only=True)
    return FileResponse(path, media_type="image/png")
