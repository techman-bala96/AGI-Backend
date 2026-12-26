"""Templates HTTP API — delegates to TemplateService (API vs service vs repository)."""
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.deps import get_template_service
from app.schemas import BlueprintSlot, SlotBrief, TemplateDetail, TemplateOut
from app.services.template_service import TemplateService

router = APIRouter(prefix="/templates", tags=["templates"])


class SlotLayerInfoUpdate(BaseModel):
    placing: str | None = None
    rule: str | None = None
    edit: str | None = None


class SlotInstructionUpdate(BaseModel):
    instruction_text: str
    slot_brief: SlotBrief | None = None


@router.post("/upload", response_model=TemplateDetail)
async def upload_template(
    event_type: str = Form(...),
    orientation: str = Form(...),
    sheet_size: str = Form(...),
    style_type: str = Form(...),
    template_file: UploadFile = File(...),
    style_family: str | None = Form(default=None),
    resolution_dpi: int | None = Form(default=None),
    color_mode: str | None = Form(default=None),
    bit_depth: int | None = Form(default=None),
    svc: TemplateService = Depends(get_template_service),
) -> TemplateDetail:
    try:
        return await svc.upload_from_psd(
            event_type=event_type,
            orientation=orientation,
            sheet_size=sheet_size,
            style_type=style_type,
            template_file=template_file,
            style_family=style_family,
            resolution_dpi=resolution_dpi,
            color_mode=color_mode,
            bit_depth=bit_depth,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/role-registry")
async def role_registry() -> dict:
    """Canonical people for all 13 events, with Tamil names."""
    from app.template_library.slot_rules import registry_export

    return registry_export()


@router.get("/role-registry.csv")
async def role_registry_csv() -> Response:
    from app.template_library.slot_rules import registry_csv

    return Response(
        content=registry_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=role-registry.csv"},
    )


@router.get("/catalog")
async def template_catalog() -> dict:
    """Counts for every event, look, orientation, and print size."""
    from app.template_library.spread_library import catalog_summary

    return catalog_summary()


@router.get("/", response_model=list[TemplateOut])
async def list_templates(
    event_type: str | None = Query(default=None, description="Event pack filter (first)"),
    style_family: str | None = Query(
        default=None,
        description="Album look: traditional | candid | traditional_candid (Traditional + Candid)",
    ),
    sheet_size: str | None = Query(default=None, description="e.g. 15x28"),
    resolution_dpi: int | None = Query(default=None, description="e.g. 300"),
    bit_depth: int | None = Query(default=None, description="e.g. 8 or 16"),
    color_mode: str | None = Query(default=None, description="e.g. RGB"),
    orientation: str | None = Query(default=None),
    style_type: str | None = Query(default=None),
    svc: TemplateService = Depends(get_template_service),
) -> list[TemplateOut]:
    try:
        return await svc.list_templates(
            event_type=event_type,
            orientation=orientation,
            sheet_size=sheet_size,
            style_type=style_type,
            style_family=style_family,
            resolution_dpi=resolution_dpi,
            bit_depth=bit_depth,
            color_mode=color_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{template_id}/slot-rules")
async def template_slot_rules(
    template_id: str,
    registered: str | None = Query(
        default=None,
        description="Face registry, e.g. bride:1,groom:1,priest:1. Omit to get the unbound rules.",
    ),
) -> dict:
    """Slot rules for step 06. Pass registered roles to see ready / flagged status."""
    from app.template_library.slot_rules import rules_for_template_id

    counts: dict[str, int] | None
    if registered is None:
        counts = None
    else:
        counts = {}
        for part in registered.split(","):
            piece = part.strip()
            if not piece:
                continue
            if ":" in piece:
                key, raw_count = piece.split(":", 1)
                counts[key.strip()] = int(raw_count)
            else:
                counts[piece] = counts.get(piece, 0) + 1
    payload = rules_for_template_id(template_id, counts)
    if payload is None:
        raise HTTPException(status_code=404, detail="Template not found.")
    return payload


@router.get("/{template_id}/album-edit")
async def album_edit(template_id: str) -> dict:
    """Editor hooks: cycle the look's layouts, swap a photo, pin a role. Masks stay."""
    from app.template_library.quality_gate import LOOK_PALETTES
    from app.template_library.spread_library import get_spread

    spread = get_spread(template_id)
    if spread is None:
        raise HTTPException(status_code=404, detail="Template not found.")
    gaps = []
    for slot in spread.slots:
        gaps.extend(slot.metadata.get("subject_gaps") or [])
    return {
        "template_id": template_id,
        "event": spread.event_key,
        "look": spread.look,
        "index": spread.index,
        "chapter": spread.slots[0].metadata.get("chapter") if spread.slots else None,
        "archetype": spread.slots[0].metadata.get("archetype") if spread.slots else None,
        "archetype_cycle": list(LOOK_PALETTES.get(spread.look, ())),
        "subject_gaps": gaps,
        "swap_keeps_mask": True,
        "pin_role": True,
        "reflow_from_cut": True,
        "safe_mm": 10,
        "bleed_mm": 3,
        "slots": [
            {
                "slot_name": slot.slot_name,
                "role": slot.metadata.get("role"),
                "preview_photo": slot.metadata.get("preview_photo"),
                "mask": (slot.metadata.get("mask") or {}).get("shape"),
                "required_subjects": slot.metadata.get("required_subjects") or [],
                "pinned": False,
            }
            for slot in spread.slots
        ],
    }


@router.get("/{template_id}/filled-preview")
async def filled_preview(template_id: str) -> Response:
    """Album-page preview. Print PSDs stay empty; this view uses sample photos."""
    from app.template_library.preview_render import render_filled_preview
    from app.template_library.spread_library import drive_template_ids, get_spread

    spread = get_spread(template_id)
    if spread is not None:
        return Response(content=render_filled_preview(spread), media_type="image/jpeg")
    sample = drive_template_ids().get(template_id)
    if sample:
        from pathlib import Path

        preview = Path("fixtures/real_psd_pack") / sample["key"] / "preview.png"
        if preview.exists():
            return Response(content=preview.read_bytes(), media_type="image/png")
    raise HTTPException(status_code=404, detail="Template not found.")


@router.get("/{template_id}", response_model=TemplateDetail)
async def get_template(
    template_id: str,
    svc: TemplateService = Depends(get_template_service),
) -> TemplateDetail:
    detail = await svc.get_template_detail(template_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Template not found.")
    return detail


@router.get("/{template_id}/slots", response_model=list[BlueprintSlot])
async def get_template_slots(
    template_id: str,
    svc: TemplateService = Depends(get_template_service),
) -> list[BlueprintSlot]:
    slots = await svc.get_template_slots(template_id)
    if slots is None:
        raise HTTPException(status_code=404, detail="Template not found.")
    return slots


@router.patch("/{template_id}/slots/{slot_name}/instruction", response_model=BlueprintSlot)
async def update_slot_instruction(
    template_id: str,
    slot_name: str,
    payload: SlotInstructionUpdate,
    svc: TemplateService = Depends(get_template_service),
) -> BlueprintSlot:
    updated = await svc.update_slot_instruction(
        template_id,
        slot_name,
        payload.instruction_text,
        slot_brief=payload.slot_brief,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Template slot not found.")
    return updated


@router.patch("/{template_id}/slots/{slot_name}/layer-info", response_model=BlueprintSlot)
async def update_slot_layer_info(
    template_id: str,
    slot_name: str,
    payload: SlotLayerInfoUpdate,
    svc: TemplateService = Depends(get_template_service),
) -> BlueprintSlot:
    """Change a slot's placing / rule / edit without re-uploading the PSD."""
    updated, invalid = await svc.update_slot_layer_info(
        template_id,
        slot_name,
        placing=payload.placing,
        rule=payload.rule,
        edit=payload.edit,
    )
    if invalid is not None:
        raise HTTPException(status_code=422, detail={"errors": invalid["errors"]})
    if not updated:
        raise HTTPException(status_code=404, detail="Template slot not found.")
    return updated


@router.delete("/{template_id}")
async def delete_template(
    template_id: str,
    svc: TemplateService = Depends(get_template_service),
) -> dict[str, str]:
    ok = await svc.delete_template(template_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Template not found.")
    return {"message": "Template deleted", "template_id": template_id}


@router.post("/{template_id}/render")
async def render_template_endpoint(
    template_id: str,
    files: list[UploadFile] = File(default=[]),
    svc: TemplateService = Depends(get_template_service),
) -> Response:
    png_bytes = await svc.render_template_png_async(template_id, files)
    if png_bytes is None:
        raise HTTPException(status_code=404, detail="Template or blueprint file not found.")
    return Response(content=png_bytes, media_type="image/png")
