"""Slot rule CRUD."""
from fastapi import HTTPException

from ..models.models import SlotRule
from ..repositories.sheet_slot_repository import SheetSlotRepository
from ..repositories.slot_rule_repository import SlotRuleRepository
from ..schemas.album import SlotRuleCreate, SlotRuleUpdate


class SlotRuleService:
    def __init__(self, slots: SheetSlotRepository, rules: SlotRuleRepository) -> None:
        self._slots = slots
        self._rules = rules

    async def create(self, payload: SlotRuleCreate) -> SlotRule:
        if not await self._slots.slot_exists(payload.slot_id):
            raise HTTPException(status_code=404, detail="Slot not found")
        rule = SlotRule(
            slot_id=payload.slot_id,
            logic_json=payload.logic_json,
            must_include=payload.must_include,
            must_not_include=payload.must_not_include,
            must_include_roles=payload.must_include_roles,
            must_exclude_roles=payload.must_exclude_roles,
            scene_type=payload.scene_type,
            chapter=payload.chapter,
            min_faces=payload.min_faces,
            max_faces=payload.max_faces,
            min_quality_score=payload.min_quality_score,
            priority=payload.priority,
            pose_type=payload.pose_type,
            required_objects=payload.required_objects,
        )
        await self._rules.add(rule)
        await self._rules.commit()
        await self._rules.refresh(rule)
        return rule

    async def get_by_slot(self, slot_id: int) -> SlotRule | None:
        return await self._rules.get_by_slot_id(slot_id)

    async def update(self, rule_id: int, payload: SlotRuleUpdate) -> SlotRule:
        rule = await self._rules.get_by_id(rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail="Slot rule not found")
        for k, v in payload.model_dump(exclude_unset=True).items():
            setattr(rule, k, v)
        await self._rules.commit()
        await self._rules.refresh(rule)
        return rule

    async def delete(self, rule_id: int) -> None:
        rule = await self._rules.get_by_id(rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail="Slot rule not found")
        await self._rules.delete(rule)
        await self._rules.commit()
