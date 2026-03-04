"""Templates API: CRUD for owners (RBAC), GET for users (Pages 2, 3). Slot detection is frontend-only."""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import uuid
from ...db.session import get_db
from ...models.models import Template, TemplateSheet
from ...schemas.album import TemplateCreate, TemplateResponse, TemplateSheetResponse
from ...api.deps import RequireOwner
from ...services.storage import storage_service

router = APIRouter()


@router.post("/", response_model=TemplateResponse)
async def create_template(
    payload: TemplateCreate,
    current_user: RequireOwner,
    db: AsyncSession = Depends(get_db),
):
    """Page 2 (Admin/Owner only): Register new template. Creates TemplateSheet rows from template_json."""
    t = Template(
        event_type_id=payload.event_type_id,
        orientation=payload.orientation,
        sheet_size=payload.sheet_size,
        min_sheets=payload.min_sheets,
        max_sheets=payload.max_sheets,
        preview_image_url=payload.preview_image_url,
        template_json=payload.template_json,
        version=payload.version,
        is_public=payload.is_public,
        owner_id=current_user.id,
    )
    db.add(t)
    await db.flush()
    # Build TemplateSheet rows from template_json (sheets or single frames)
    tj = payload.template_json or {}
    sheets_data = tj.get("sheets")
    if not sheets_data and "frames" in tj:
        sheets_data = [{"sheet_index": 0, "frames": tj["frames"]}]
    if not sheets_data:
        sheets_data = [{"sheet_index": 0, "frames": []}]
    for sh in sheets_data:
        sheet_index = sh.get("sheet_index", 0)
        frames = sh.get("frames", [])
        layout = {"frames": frames}
        ts = TemplateSheet(template_id=t.id, sheet_index=sheet_index, layout_json=layout)
        db.add(ts)
    await db.commit()
    await db.refresh(t)
    return t


@router.get("/{template_id}", response_model=TemplateResponse)
async def get_template(template_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Template).where(Template.id == template_id))
    t = result.scalar_one_or_none()
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")
    return t


@router.get("/{template_id}/sheets", response_model=list[TemplateSheetResponse])
async def list_template_sheets(template_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(TemplateSheet)
        .where(TemplateSheet.template_id == template_id)
        .order_by(TemplateSheet.sheet_index)
    )
    return result.scalars().all()


@router.get("/", response_model=list[TemplateResponse])
async def list_templates(
    event_type_id: int | None = None,
    orientation: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    q = select(Template)
    if event_type_id is not None:
        q = q.where(Template.event_type_id == event_type_id)
    if orientation is not None:
        q = q.where(Template.orientation == orientation)
    q = q.order_by(Template.id)
    result = await db.execute(q)
    return result.scalars().all()


@router.post("/import-image")
async def import_template_image(file: UploadFile = File(...)):
    """Upload a template as JPEG or PNG. Image is stored; returns composite_url. Slot detection is done in the frontend."""
    fn = (file.filename or "").lower()
    if not fn.endswith((".jpg", ".jpeg", ".png")):
        raise HTTPException(status_code=400, detail="JPEG or PNG file required")
    body = await file.read()
    suffix = ".png" if fn.endswith(".png") else ".jpg"
    content_type = "image/png" if suffix == ".png" else "image/jpeg"
    prefix = f"templates/imports/{uuid.uuid4().hex}"
    key = f"{prefix}/composite{suffix}"
    storage_service.s3.put_object(
        Bucket=storage_service.bucket_name,
        Key=key,
        Body=body,
        ContentType=content_type,
    )
    composite_url = storage_service.get_presigned_url(key, expires_in=3600)
    return {"composite_key": key, "composite_url": composite_url, "frames": []}
