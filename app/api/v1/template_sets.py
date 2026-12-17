"""Published template sets for album generation. Drafts are not listed here."""
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from ...api.deps import CurrentUser, CurrentUserOptional, get_template_set_service
from ...schemas.template_set import TemplateSetResponse
from ...services.template_set_catalog import CategoryError, normalize_event, parse_category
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


@router.get("/ready", response_model=list[TemplateSetResponse])
async def list_ready_template_sets(
    user: CurrentUserOptional,
    event: str = Query(..., description="Event slug"),
    categories: str = Query("", description="Comma separated event categories"),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    """Published sets for the chosen event; sets sharing more of the chosen categories come first."""
    try:
        slug = normalize_event(event)
    except CategoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await svc.ready_sets(event=slug, categories=categories.split(",") if categories else [], viewer_id=user.id if user else None)


@router.post("/mine", response_model=TemplateSetResponse)
async def create_my_template_set(
    user: CurrentUser,
    name: str = Form(...),
    event: str = Form(...),
    categories: str = Form(""),
    orientation: str = Form("landscape"),
    size: str = Form("15x28"),
    design: str = Form(""),
    files: list[UploadFile] | None = File(default=None),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    """Any signed-in user can add templates: PSD upload or a Template Creator design.

    An admin's set is global (every user sees it). Anyone else's set is private to them."""
    payloads = [((item.filename or "template.psd"), await item.read()) for item in files or []]
    parsed = None
    if design:
        try:
            parsed = json.loads(design)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="design is not valid JSON") from exc
    is_admin = (getattr(user, "role", "") or "").upper() == "ADMIN"
    return await svc.create(
        name=name,
        event=event,
        look="traditional",
        orientation=orientation,
        size=size,
        payloads=payloads,
        user_id=user.id,
        categories=categories,
        visibility="global" if is_admin else "private",
        design=parsed,
        auto_ready=True,
    )


@router.get("/{set_id}", response_model=TemplateSetResponse)
async def get_published_template_set(
    set_id: int,
    user: CurrentUserOptional,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.get(set_id, published_only=True, viewer_id=user.id if user else None)


@router.get("/{set_id}/slots")
async def published_slot_layout(
    set_id: int,
    user: CurrentUserOptional,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    """Slot shapes and placing | rule | edit of a published set, for the user's Configure Slots step."""
    await svc.get(set_id, published_only=True, viewer_id=user.id if user else None)
    doc = await svc.slot_rules(set_id)
    for item in doc.get("files") or []:
        if item.get("thumbnail_url"):
            item["thumbnail_url"] = f"/api/v1/template-sets/{set_id}/templates/{item['file_id']}/thumbnail"
    return doc


@router.get("/{set_id}/templates/{file_id}/thumbnail")
async def published_thumbnail(
    set_id: int,
    file_id: int,
    user: CurrentUserOptional,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    path = await svc.thumbnail_path(set_id, file_id, published_only=True, viewer_id=user.id if user else None)
    return FileResponse(path, media_type="image/png")
