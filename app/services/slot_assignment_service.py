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
                    elif img:
                        key = img.preview_url or img.storage_path
                        preview_url = storage_service.playback_url(key)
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
            img = await self._images.get_by_id(payload.image_id)
            if not img:
                raise HTTPException(status_code=404, detail="Image not found")
            from .fill_assign import guard_swap

            sheets = await self._sheets_slots.list_sheets_for_album_ordered(img.album_id)
            taken: dict[str, str | None] = {}
            other_row = None
            for sheet in sheets:
                for other in await self._sheets_slots.list_slots_for_sheet_ordered(sheet.id):
                    taken[str(other.id)] = str(other.image_id) if other.image_id else None
                    if other.image_id == img.id and other.id != sl.id:
                        other_row = other
            action, other_id = guard_swap(taken, str(sl.id), str(img.id), allow_swap=bool(payload.swap))
            if action == "block":
                raise HTTPException(
                    status_code=409,
                    detail=f"This photo is already in another hole. Swap the two holes instead of using it twice.",
                )
            if action == "swap" and other_row is not None:
                other_row.image_id, sl.image_id = sl.image_id, other_row.image_id
            else:
                sl.image_id = img.id
        if payload.edit_params is not None:
            sl.edit_params = {**(sl.edit_params or {}), **payload.edit_params}
        if payload.crop_data is not None:
            sl.crop_data = payload.crop_data
        if payload.rotation is not None:
            sl.rotation = payload.rotation
        if payload.filter_data is not None:
            sl.filter_data = payload.filter_data
        sl.status = "MANUAL_OVERRIDE" if sl.image_id else sl.status
        await self._sheets_slots.commit()
        await self._sheets_slots.refresh(sl)
        return self._slot_response(sl)
