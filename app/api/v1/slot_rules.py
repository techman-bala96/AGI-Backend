"""Slot rules API: Page 6 – Define must_include, must_not_include, logic per slot."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...db.session import get_db
from ...models.models import Slot, SlotRule
from ...schemas.album import SlotRuleCreate, SlotRuleUpdate, SlotRuleResponse

router = APIRouter()


@router.post("/", response_model=SlotRuleResponse)
async def create_slot_rule(payload: SlotRuleCreate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Slot).where(Slot.id == payload.slot_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Slot not found")
    rule = SlotRule(
        slot_id=payload.slot_id,
        logic_json=payload.logic_json,
        must_include=payload.must_include,
        must_not_include=payload.must_not_include,
        min_faces=payload.min_faces,
        max_faces=payload.max_faces,
        min_quality_score=payload.min_quality_score,
        priority=payload.priority,
        pose_type=payload.pose_type,
        required_objects=payload.required_objects,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.get("/slot/{slot_id}", response_model=SlotRuleResponse | None)
async def get_slot_rule(slot_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SlotRule).where(SlotRule.slot_id == slot_id))
    return result.scalar_one_or_none()


@router.patch("/{rule_id}", response_model=SlotRuleResponse)
async def update_slot_rule(
    rule_id: int,
    payload: SlotRuleUpdate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(SlotRule).where(SlotRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=404, detail="Slot rule not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.delete("/{rule_id}")
async def delete_slot_rule(rule_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SlotRule).where(SlotRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=404, detail="Slot rule not found")
    await db.delete(rule)
    await db.commit()
    return {"message": "Deleted"}
