"""Slot assignments API: Page 8 – PATCH per-slot edit params (non-destructive)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...db.session import get_db
from ...models.models import Slot, Sheet, Image as DBImage
from ...schemas.album import SlotAssignmentUpdate, SlotResponse
from ...services.storage import storage_service

router = APIRouter()


@router.get("/album/{album_id}/sheets", response_model=list)
async def list_album_sheets_with_slots(album_id: int, db: AsyncSession = Depends(get_db)):
    from ...schemas.album import SheetResponse
    result = await db.execute(
        select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order)
    )
    sheets = result.scalars().all()
    out = []
    for s in sheets:
        slot_res = await db.execute(
            select(Slot).where(Slot.sheet_id == s.id).order_by(Slot.z_index)
        )
        slots = slot_res.scalars().all()
        slot_list = []
        for sl in slots:
            preview_url = None
            if sl.image_id:
                img_r = await db.execute(select(DBImage).where(DBImage.id == sl.image_id))
                img = img_r.scalar_one_or_none()
                if img and getattr(img, "preview_url", None):
                    preview_url = storage_service.get_presigned_url(img.preview_url, expires_in=3600)
            slot_list.append(
                SlotResponse(
                    id=sl.id,
                    sheet_id=sl.sheet_id,
                    slot_id_in_layout=sl.slot_id_in_layout,
                    x_pct=sl.x_pct or 0,
                    y_pct=sl.y_pct or 0,
                    width_pct=sl.width_pct or 100,
                    height_pct=sl.height_pct or 100,
                    z_index=sl.z_index or 0,
                    instructions=sl.instructions,
                    image_id=sl.image_id,
                    score=sl.score,
                    status=sl.status or "EMPTY",
                    edit_params=sl.edit_params,
                    crop_data=sl.crop_data,
                    rotation=sl.rotation or 0,
                    filter_data=sl.filter_data,
                    freehand_path=sl.freehand_path,
                    preview_url=preview_url,
                )
            )
        out.append(
            SheetResponse(
                id=s.id,
                album_id=s.album_id,
                order=s.order,
                layout_json=s.layout_json,
                background_rgb=s.background_rgb,
                slots=slot_list,
            )
        )
    return out


@router.get("/slots/{slot_id}", response_model=SlotResponse)
async def get_slot(slot_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Slot).where(Slot.id == slot_id))
    sl = result.scalar_one_or_none()
    if not sl:
        raise HTTPException(status_code=404, detail="Slot not found")
    return SlotResponse(
        id=sl.id,
        sheet_id=sl.sheet_id,
        slot_id_in_layout=sl.slot_id_in_layout,
        x_pct=sl.x_pct or 0,
        y_pct=sl.y_pct or 0,
        width_pct=sl.width_pct or 100,
        height_pct=sl.height_pct or 100,
        z_index=sl.z_index or 0,
        instructions=sl.instructions,
        image_id=sl.image_id,
        score=sl.score,
        status=sl.status or "EMPTY",
        edit_params=sl.edit_params,
        crop_data=sl.crop_data,
        rotation=sl.rotation or 0,
        filter_data=sl.filter_data,
        freehand_path=sl.freehand_path,
    )


@router.patch("/slots/{slot_id}", response_model=SlotResponse)
async def update_slot_assignment(
    slot_id: int,
    payload: SlotAssignmentUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Page 8: Save non-destructive edit params (brightness, contrast, crop, rotation)."""
    result = await db.execute(select(Slot).where(Slot.id == slot_id))
    sl = result.scalar_one_or_none()
    if not sl:
        raise HTTPException(status_code=404, detail="Slot not found")
    if payload.edit_params is not None:
        sl.edit_params = {**(sl.edit_params or {}), **payload.edit_params}
    if payload.crop_data is not None:
        sl.crop_data = payload.crop_data
    if payload.rotation is not None:
        sl.rotation = payload.rotation
    if payload.filter_data is not None:
        sl.filter_data = payload.filter_data
    sl.status = "MANUAL_OVERRIDE"
    await db.commit()
    await db.refresh(sl)
    return SlotResponse(
        id=sl.id,
        sheet_id=sl.sheet_id,
        slot_id_in_layout=sl.slot_id_in_layout,
        x_pct=sl.x_pct or 0,
        y_pct=sl.y_pct or 0,
        width_pct=sl.width_pct or 100,
        height_pct=sl.height_pct or 100,
        z_index=sl.z_index or 0,
        instructions=sl.instructions,
        image_id=sl.image_id,
        score=sl.score,
        status=sl.status,
        edit_params=sl.edit_params,
        crop_data=sl.crop_data,
        rotation=sl.rotation,
        filter_data=sl.filter_data,
        freehand_path=sl.freehand_path,
    )
