"""Sheet/slot read models and non-destructive assignment edits."""
from fastapi import HTTPException

from ..repositories.image_repository import ImageRepository
from ..repositories.sheet_slot_repository import SheetSlotRepository
from ..schemas.album import SheetResponse, SlotAssignmentUpdate, SlotResponse
from ..services.storage import storage_service


class SlotAssignmentService:
    def __init__(self, sheets_slots: SheetSlotRepository, images: ImageRepository) -> None:
        self._sheets_slots = sheets_slots
        self._images = images

    def _slot_response(self, sl, preview_url: str | None = None) -> SlotResponse:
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
            preview_url=preview_url,
        )

    async def list_album_sheets_with_slots(self, album_id: int) -> list[SheetResponse]:
        sheets = await self._sheets_slots.list_sheets_for_album_ordered(album_id)
        out: list[SheetResponse] = []
        for s in sheets:
            slots = await self._sheets_slots.list_slots_for_sheet_ordered(s.id)
            slot_list: list[SlotResponse] = []
            for sl in slots:
                preview_url = None
                if sl.image_id:
                    img = await self._images.get_by_id(sl.image_id)
                    if img and storage_service.local_path(img.storage_path or ""):
                        preview_url = f"/api/v1/images/local/{img.id}"
                    elif img and getattr(img, "preview_url", None):
                        preview_url = storage_service.get_presigned_url(img.preview_url, expires_in=3600)
                slot_list.append(self._slot_response(sl, preview_url))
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

    async def get_slot(self, slot_id: int) -> SlotResponse:
        sl = await self._sheets_slots.get_slot_by_id(slot_id)
        if not sl:
            raise HTTPException(status_code=404, detail="Slot not found")
        return self._slot_response(sl)

    async def update_assignment(self, slot_id: int, payload: SlotAssignmentUpdate) -> SlotResponse:
        sl = await self._sheets_slots.get_slot_by_id(slot_id)
        if not sl:
            raise HTTPException(status_code=404, detail="Slot not found")
        if payload.image_id is not None:
            sl.image_id = payload.image_id
        if payload.edit_params is not None:
            sl.edit_params = {**(sl.edit_params or {}), **payload.edit_params}
        if payload.crop_data is not None:
            sl.crop_data = payload.crop_data
        if payload.rotation is not None:
            sl.rotation = payload.rotation
        if payload.filter_data is not None:
            sl.filter_data = payload.filter_data
        sl.status = "MANUAL_OVERRIDE"
        await self._sheets_slots.commit()
        await self._sheets_slots.refresh(sl)
        return self._slot_response(sl)
