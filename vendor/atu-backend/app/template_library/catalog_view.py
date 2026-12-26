"""Gambit list/detail records for the spread library and the five Drive PSDs."""
from __future__ import annotations

from app.config import settings
from app.schemas import BlueprintSlot, LayoutText, SlotBBox, SlotBBoxNormalized, SlotBrief, TemplateDetail, TemplateOut
from app.template_library.print_spec import BIT_DEPTH, COLOR_MODE, PRINT_DPI
from app.template_library.spread_library import (
    LIBRARY_CREATED_AT,
    SpreadTemplate,
    drive_template_ids,
    get_spread,
    load_drive_blueprint,
    query_spreads,
)


def _api_url(path: str) -> str:
    base = settings.public_base_url.rstrip("/")
    prefix = settings.api_prefix.rstrip("/")
    return f"{base}{prefix}{path}"


def _slot_models(template: SpreadTemplate) -> list[BlueprintSlot]:
    slots: list[BlueprintSlot] = []
    for index, slot in enumerate(template.slots):
        slots.append(
            BlueprintSlot(
                slot_name=slot.slot_name,
                bbox=SlotBBox(x=slot.x, y=slot.y, w=slot.w, h=slot.h),
                bbox_norm=SlotBBoxNormalized(
                    x=round(slot.x / template.width, 6),
                    y=round(slot.y / template.height, 6),
                    w=round(slot.w / template.width, 6),
                    h=round(slot.h / template.height, 6),
                ),
                instruction_text=slot.metadata.get("instruction"),
                slot_brief=SlotBrief.model_validate(
                    {
                        "scene_type": slot.metadata.get("scene_type"),
                        "chapter": slot.metadata.get("chapter"),
                        "must_include_roles": slot.metadata.get("roles") or [],
                        "must_exclude_roles": slot.metadata.get("exclude") or [],
                        "min_faces": slot.metadata.get("min_faces"),
                        "max_faces": slot.metadata.get("max_faces"),
                        "pose_type": slot.metadata.get("pose_type"),
                        "required_objects": slot.metadata.get("objects") or [],
                        "free_text": slot.metadata.get("instruction"),
                        "raw_layer_name": slot.layer_name,
                        "source": "layer_metadata",
                        "requirement": slot.requirement,
                        "shot_type": slot.shot_type,
                        "label": slot.metadata.get("label"),
                        "roles_allowed": slot.metadata.get("roles_allowed") or [],
                    }
                ),
                mask_type="alpha",
                z_index=index,
                blend_mode="normal",
            )
        )
    return slots


def _slots_from_engine(template: SpreadTemplate) -> list[BlueprintSlot]:
    """Window plan from the album engine when the catalog left this spread without stored slots
    (pages marked for manual review still have a layout)."""
    try:
        from app.template_library.album_engine import design_spread
        from app.template_library.spread_library import SpreadSlot, SpreadTemplate as ST

        spread = design_spread(template.event_key, template.look, template.orientation, template.sheet_size, template.index)
    except Exception:
        return []
    built = []
    for cat in spread.slots:
        built.append(
            SpreadSlot(
                slot_name=cat.slot_name,
                layer_name=cat.slot_name,
                metadata={
                    "instruction": f"{cat.chapter.replace('_', ' ').title()} {cat.shot_type.replace('_', ' ')}",
                    "scene_type": cat.shot_type,
                    "chapter": cat.chapter,
                    "roles": list(cat.required_roles),
                    "exclude": [],
                    "min_faces": 0 if cat.requirement == "optional" else 1,
                    "max_faces": None,
                    "pose_type": "detail" if cat.shot_type in {"detail", "details_props", "venue"} else "posed",
                    "objects": list(cat.subject_tags),
                    "label": f"{cat.chapter.replace('_', ' ').title()} — {cat.shot_type.replace('_', ' ').title()}",
                    "roles_allowed": list(cat.optional_roles),
                },
                x=cat.x, y=cat.y, w=cat.w, h=cat.h,
                kind="photo",
                requirement=cat.requirement,
                shot_type=cat.shot_type,
            )
        )
    proxy = ST(
        template_id=template.template_id, event_key=template.event_key, event_type=template.event_type,
        look=template.look, look_label=template.look_label, orientation=template.orientation,
        sheet_size=template.sheet_size, width=template.width, height=template.height, index=template.index,
        slots=tuple(built), storage_key=template.storage_key,
    )
    return _slot_models(proxy)


def _layout_texts(template: SpreadTemplate) -> list[LayoutText]:
    """Folio marks, plus a chapter title when the engine placed one."""
    width, height = max(1, template.width), max(1, template.height)
    folio_h = round(100 * 80 / height, 4)
    texts = [
        LayoutText(kind="folio", x_pct=3, y_pct=round(100 - folio_h - 2, 4), w_pct=12, h_pct=folio_h, text=str(template.index * 2 - 1), align="left"),
        LayoutText(kind="folio", x_pct=85, y_pct=round(100 - folio_h - 2, 4), w_pct=12, h_pct=folio_h, text=str(template.index * 2), align="right"),
    ]
    chapter = ""
    if template.slots:
        chapter = (template.slots[0].metadata or {}).get("chapter") or ""
    if chapter:
        # A title band on the quieter page: left if the first window sits on the right, otherwise top-left.
        xs = [100 * s.x / width for s in template.slots]
        left = all(x >= 48 for x in xs)
        texts.append(LayoutText(
            kind="title",
            x_pct=8 if left else 8,
            y_pct=18 if left else 3.2,
            w_pct=36 if left else 40,
            h_pct=22 if left else 9,
            text=chapter.replace("_", " ").title(),
            sub="",
            align="left",
        ))
    return texts


def spread_to_out(template: SpreadTemplate) -> TemplateOut:
    slots = _slot_models(template)
    return TemplateOut(
        id=template.template_id,
        event_type=template.event_type,
        orientation=template.orientation,
        sheet_size=template.sheet_size,
        style_type=template.style_type,
        style_family=template.look,
        resolution_dpi=PRINT_DPI,
        color_mode=COLOR_MODE,
        bit_depth=BIT_DEPTH,
        folder_path=template.storage_key.rsplit("/", 1)[0],
        preview_url=_api_url(f"/templates/{template.template_id}/filled-preview"),
        blueprint_path=_api_url(f"/templates/{template.template_id}"),
        canvas_width=template.width,
        canvas_height=template.height,
        created_at=LIBRARY_CREATED_AT,
        slots=slots,
        texts=_layout_texts(template),
    )


def spread_to_detail(template: SpreadTemplate) -> TemplateDetail:
    # slots already come from spread_to_out; passing them again raises TypeError.
    return TemplateDetail(
        **spread_to_out(template).model_dump(),
        sheet_count=1,
        library_key=template.storage_key,
    )


def _matches_drive(sample: dict, blueprint: dict, **filters) -> bool:
    event = (filters.get("event_type") or "").strip().lower()
    if event and event not in {sample.get("event_type", "").lower(), "wedding"}:
        return False
    if event and sample.get("event_type", "").lower() != event and event != "wedding":
        return False
    look = filters.get("look")
    if look and sample.get("style_family") != look:
        return False
    orientation = filters.get("orientation")
    if orientation and blueprint.get("orientation", "").lower() != orientation:
        return False
    sheet_size = filters.get("sheet_size")
    if sheet_size and sample.get("sheet_size") != sheet_size:
        return False
    if filters.get("resolution_dpi") not in (None, sample.get("resolution_dpi")):
        return False
    if filters.get("bit_depth") not in (None, sample.get("bit_depth")):
        return False
    color = filters.get("color_mode")
    if color and str(blueprint.get("color_mode", "")).lower() != str(color).lower():
        return False
    return True


def drive_records(**filters) -> list[TemplateOut]:
    records: list[TemplateOut] = []
    for sample in drive_template_ids().values():
        blueprint = load_drive_blueprint(sample["id"])
        if not blueprint or not _matches_drive(sample, blueprint, **filters):
            continue
        records.append(
            TemplateOut(
                id=sample["id"],
                event_type=blueprint.get("event_type") or sample.get("event_type") or "wedding",
                orientation=blueprint.get("orientation") or "landscape",
                sheet_size=blueprint.get("sheet_size") or "15x28",
                style_type=blueprint.get("style_type") or "candid-drive-15x28",
                style_family=blueprint.get("style_family") or "candid",
                resolution_dpi=blueprint.get("resolution_dpi") or 300,
                color_mode=blueprint.get("color_mode") or "RGB",
                bit_depth=blueprint.get("bit_depth") or 16,
                folder_path=f"fixtures/real_psd_pack/{sample['key']}",
                preview_url=_api_url(f"/templates/{sample['id']}/filled-preview"),
                blueprint_path=_api_url(f"/templates/{sample['id']}"),
                canvas_width=blueprint["canvas"]["width"],
                canvas_height=blueprint["canvas"]["height"],
                created_at=LIBRARY_CREATED_AT,
            )
        )
    return records


def drive_detail(template_id: str) -> TemplateDetail | None:
    blueprint = load_drive_blueprint(template_id)
    if not blueprint:
        return None
    sample = drive_template_ids()[template_id]
    slots = [BlueprintSlot.model_validate(item) for item in blueprint.get("slots") or []]
    base = drive_records(
        event_type=blueprint.get("event_type"),
        look=blueprint.get("style_family"),
        orientation=blueprint.get("orientation"),
        sheet_size=blueprint.get("sheet_size"),
    )
    match = next((item for item in base if item.id == template_id), None)
    if match is None:
        return None
    return TemplateDetail(**match.model_dump(), slots=slots, library_key=f"drive/{sample['key']}")


def library_detail(template_id: str) -> TemplateDetail | None:
    spread = get_spread(template_id)
    if spread is not None:
        return spread_to_detail(spread)
    return drive_detail(template_id)


def list_gambits(
    *,
    event_type: str | None,
    orientation: str | None,
    sheet_size: str | None,
    style_family: str | None,
    resolution_dpi: int | None,
    bit_depth: int | None,
    color_mode: str | None,
    limit: int,
) -> list[TemplateOut]:
    # Event + orientation + size is one Gambit page of looks (3 × 50, plus Drive).
    full_cell = all([event_type, orientation, sheet_size])
    spreads = query_spreads(
        event_type=event_type,
        look=style_family,
        orientation=orientation,
        sheet_size=sheet_size,
        resolution_dpi=resolution_dpi,
        bit_depth=bit_depth,
        color_mode=color_mode,
        limit=None if full_cell else limit,
    )
    records = [spread_to_out(item) for item in spreads]
    records.extend(
        drive_records(
            event_type=event_type,
            look=style_family,
            orientation=orientation,
            sheet_size=sheet_size,
            resolution_dpi=resolution_dpi,
            bit_depth=bit_depth,
            color_mode=color_mode,
        )
    )
    if not full_cell and len(records) > 80:
        return records[: max(1, limit)]
    return records
