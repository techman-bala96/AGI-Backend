"""Slot assignments API — delegates to SlotAssignmentService."""
from fastapi import APIRouter, Depends

from ...api.deps import get_slot_assignment_service
from ...schemas.album import SlotAssignmentUpdate, SlotResponse
from ...services.slot_assignment_service import SlotAssignmentService

router = APIRouter()


@router.get("/album/{album_id}/sheets", response_model=list)
async def list_album_sheets_with_slots(
    album_id: int,
    svc: SlotAssignmentService = Depends(get_slot_assignment_service),
):
    return await svc.list_album_sheets_with_slots(album_id)


@router.get("/slots/{slot_id}", response_model=SlotResponse)
async def get_slot(
    slot_id: int,
    svc: SlotAssignmentService = Depends(get_slot_assignment_service),
):
    return await svc.get_slot(slot_id)


@router.patch("/slots/{slot_id}", response_model=SlotResponse)
async def update_slot_assignment(
    slot_id: int,
    payload: SlotAssignmentUpdate,
    svc: SlotAssignmentService = Depends(get_slot_assignment_service),
):
    return await svc.update_assignment(slot_id, payload)
