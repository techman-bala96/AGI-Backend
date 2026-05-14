"""Slot rules API — delegates to SlotRuleService."""
from fastapi import APIRouter, Depends

from ...api.deps import get_slot_rule_service
from ...schemas.album import SlotRuleCreate, SlotRuleResponse, SlotRuleUpdate
from ...services.slot_rule_service import SlotRuleService

router = APIRouter()


@router.post("/", response_model=SlotRuleResponse)
async def create_slot_rule(
    payload: SlotRuleCreate,
    svc: SlotRuleService = Depends(get_slot_rule_service),
):
    return await svc.create(payload)


@router.get("/slot/{slot_id}", response_model=SlotRuleResponse | None)
async def get_slot_rule(
    slot_id: int,
    svc: SlotRuleService = Depends(get_slot_rule_service),
):
    return await svc.get_by_slot(slot_id)


@router.patch("/{rule_id}", response_model=SlotRuleResponse)
async def update_slot_rule(
    rule_id: int,
    payload: SlotRuleUpdate,
    svc: SlotRuleService = Depends(get_slot_rule_service),
):
    return await svc.update(rule_id, payload)


@router.delete("/{rule_id}")
async def delete_slot_rule(
    rule_id: int,
    svc: SlotRuleService = Depends(get_slot_rule_service),
):
    await svc.delete(rule_id)
    return {"message": "Deleted"}
