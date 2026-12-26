"""Generate ≥50 multi-sheet album blueprints per event (Indian printer style)."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from app.schemas import (
    BlueprintCanvas,
    BlueprintData,
    BlueprintSheet,
    BlueprintSlot,
    SlotBBox,
    SlotBBoxNormalized,
    SlotBrief,
)
from app.template_library.events import (
    EVENT_KEYS,
    EVENT_PACKS,
    TEMPLATES_PER_EVENT,
    EventPack,
    SceneRecipe,
)
from app.template_library.layouts import (
    LAYOUTS,
    SHEET_PROFILES,
    STYLES,
    LayoutRecipe,
    style_family_for,
)

LIBRARY_UUID_NS = uuid.UUID("b2222222-2222-4222-8222-222222222222")

# Sheet-kind sequence builders for printer-style albums.
SPECIALTY_KINDS = ("flyleaf", "transparent", "acetate", "die_cut")


def library_template_id(event_key: str, index: int) -> str:
    """Stable UUID5 — does not collide with SAMPLE a1111111-…1101–1107 ids."""
    return str(uuid.uuid5(LIBRARY_UUID_NS, f"atu-library:{event_key}:{index:03d}"))


def _canvas_for_size(sheet_size: str, orientation: str = "Landscape") -> BlueprintCanvas:
    # Approximate print pixels @ 100 DPI for layout math (AGI uses bbox_norm).
    mapping = {
        "12x36": (3600, 1200),
        "12x30": (3000, 1200),
        "12x24": (2400, 1200),
        "12x18": (1800, 1200),
        "10x15": (1500, 1000),
        "12x12": (1200, 1200),
    }
    w, h = mapping.get(sheet_size, (3600, 1200))
    if orientation.lower().startswith("port"):
        w, h = h, w
    return BlueprintCanvas(width=w, height=h)


def _norm_to_bbox(frame_x: float, frame_y: float, frame_w: float, frame_h: float, canvas: BlueprintCanvas) -> tuple[SlotBBox, SlotBBoxNormalized]:
    x = int(round(frame_x * canvas.width))
    y = int(round(frame_y * canvas.height))
    w = max(1, int(round(frame_w * canvas.width)))
    h = max(1, int(round(frame_h * canvas.height)))
    # Clamp
    if x + w > canvas.width:
        w = canvas.width - x
    if y + h > canvas.height:
        h = canvas.height - y
    bbox = SlotBBox(x=x, y=y, w=w, h=h)
    bbox_norm = SlotBBoxNormalized(
        x=round(x / canvas.width, 6),
        y=round(y / canvas.height, 6),
        w=round(w / canvas.width, 6),
        h=round(h / canvas.height, 6),
    )
    return bbox, bbox_norm


def _layer_name(slot_base: str, scene: SceneRecipe, exclude: tuple[str, ...]) -> str:
    roles = "+".join(scene.roles) if scene.roles else "any"
    faces = (
        f"{scene.min_faces}"
        if scene.min_faces == scene.max_faces
        else f"{scene.min_faces}-{scene.max_faces}"
    )
    objects = "+".join(scene.objects) if scene.objects else ""
    parts = [
        slot_base,
        f"scene={scene.scene_type}",
        f"roles={roles}",
        f"faces={faces}",
        f"pose={scene.pose_type}",
        f"chapter={scene.chapter}",
    ]
    if exclude:
        parts.append(f"exclude={'+'.join(exclude)}")
    if objects:
        parts.append(f"objects={objects}")
    return "__".join(parts)


def _instruction_for(scene: SceneRecipe, sheet_kind: str, style: str) -> str:
    base = scene.instruction.strip()
    if sheet_kind == "cover":
        return f"[{style} cover] {base}"
    if sheet_kind == "chapter":
        return f"[Chapter opener — {scene.chapter}] {base}"
    if sheet_kind == "flyleaf":
        return f"[Flyleaf] Soft opening plate — {base}"
    if sheet_kind in ("transparent", "acetate"):
        return f"[Specialty {sheet_kind}] Overlay-friendly frame — {base}"
    if sheet_kind == "closing":
        return f"[Closing spread] {base}"
    return base


def _build_slot(
    *,
    sheet_index: int,
    sheet_kind: str,
    z_index: int,
    frame_suffix: str,
    frame_box: tuple[float, float, float, float],
    scene: SceneRecipe,
    pack: EventPack,
    style: str,
    canvas: BlueprintCanvas,
    layout_key: str,
) -> BlueprintSlot:
    slot_base = f"slot-s{sheet_index:02d}-{sheet_kind}-{scene.key}-{frame_suffix}"
    bbox, bbox_norm = _norm_to_bbox(*frame_box, canvas)
    raw = _layer_name(slot_base, scene, pack.exclude_roles)
    instruction = _instruction_for(scene, sheet_kind, style)
    if scene.min_faces == 2 and scene.max_faces == 2 and len(scene.roles) >= 2:
        # Reinforce couple=2 briefing language for AGI demos / printers.
        if "exactly 2" not in instruction.lower() and "(2)" not in instruction:
            instruction = f"{instruction.rstrip('.')} (couple / pair = 2 faces)."

    brief = SlotBrief(
        scene_type=scene.scene_type,
        chapter=scene.chapter,
        must_include_roles=list(scene.roles),
        must_exclude_roles=list(pack.exclude_roles),
        min_faces=scene.min_faces if scene.min_faces > 0 else None,
        max_faces=scene.max_faces if scene.max_faces > 0 else None,
        pose_type=scene.pose_type,
        required_objects=list(scene.objects),
        free_text=f"{style} · layout={layout_key} · sheet={sheet_kind}",
        raw_layer_name=raw,
        source="template_library_generator",
        sheet_index=sheet_index,
        sheet_kind=sheet_kind,
    )
    return BlueprintSlot(
        slot_name=slot_base,
        bbox=bbox,
        bbox_norm=bbox_norm,
        instruction_text=instruction,
        slot_brief=brief,
        mask_type="alpha",
        vector_path=None,
        mask_path=None,
        transform_matrix=[1, 0, 0, 1, 0, 0],
        z_index=z_index,
        blend_mode="normal" if sheet_kind not in ("transparent", "acetate") else "multiply",
        overlaps_with=[],
    )


def _pick_layout(scene: SceneRecipe, sheet_kind: str, salt: int) -> LayoutRecipe:
    if sheet_kind == "flyleaf":
        return LAYOUTS["flyleaf_center"]
    if sheet_kind in ("transparent", "acetate", "die_cut"):
        return LAYOUTS["transparent_inset"]
    if sheet_kind == "chapter":
        return LAYOUTS["chapter_opener"]
    if sheet_kind == "cover":
        return LAYOUTS["hero_full"]
    preferred = scene.preferred_layouts or ("triptych",)
    key = preferred[salt % len(preferred)]
    return LAYOUTS.get(key) or LAYOUTS["triptych"]


def _sheet_plan(sheet_count: int, chapters: tuple[str, ...], salt: int) -> list[dict[str, Any]]:
    """Build a printer-like sheet sequence with specialty + chapter spreads."""
    plan: list[dict[str, Any]] = []
    plan.append({"kind": "cover", "title": "Cover", "specialty": None, "chapter": "cover"})
    plan.append({"kind": "flyleaf", "title": "Flyleaf", "specialty": "flyleaf", "chapter": chapters[0] if chapters else "open"})

    remaining = sheet_count - 3  # cover, flyleaf, closing reserved
    if remaining < 1:
        remaining = 1

    # Insert one transparent/acetate specialty early.
    specialty = SPECIALTY_KINDS[(salt % (len(SPECIALTY_KINDS) - 1)) + 1]  # skip flyleaf
    content_budget = remaining - 1
    chapter_every = max(3, content_budget // max(len(chapters), 1))

    content_i = 0
    chap_i = 0
    while content_i < content_budget:
        if content_i == max(1, content_budget // 3):
            plan.append(
                {
                    "kind": specialty if specialty != "die_cut" else "transparent",
                    "title": f"Specialty {specialty.title()}",
                    "specialty": specialty,
                    "chapter": chapters[chap_i % len(chapters)] if chapters else "specialty",
                }
            )
            # specialty consumes one of remaining but we already subtracted 1
        if content_i > 0 and content_i % chapter_every == 0 and chap_i < len(chapters):
            ch = chapters[chap_i % len(chapters)]
            plan.append(
                {
                    "kind": "chapter",
                    "title": f"Chapter — {ch.replace('_', ' ').title()}",
                    "specialty": None,
                    "chapter": ch,
                }
            )
            chap_i += 1
            content_i += 1
            if content_i >= content_budget:
                break
        ch = chapters[content_i % len(chapters)] if chapters else "spread"
        plan.append(
            {
                "kind": "spread",
                "title": f"Spread {content_i + 1} — {ch.replace('_', ' ').title()}",
                "specialty": None,
                "chapter": ch,
            }
        )
        content_i += 1

    # Ensure at least one transparent specialty exists.
    if not any(p["kind"] in ("transparent", "acetate") for p in plan):
        plan.insert(min(3, len(plan)), {
            "kind": "transparent",
            "title": "Transparent Overlay",
            "specialty": "transparent",
            "chapter": chapters[0] if chapters else "specialty",
        })

    plan.append({"kind": "closing", "title": "Closing", "specialty": None, "chapter": chapters[-1] if chapters else "close"})

    # Trim/pad to exact sheet_count
    if len(plan) > sheet_count:
        # Keep cover, flyleaf, specialty, closing; trim middle spreads
        head = plan[:2]
        tail = plan[-1:]
        specialty_sheets = [p for p in plan[2:-1] if p["kind"] in ("transparent", "acetate", "chapter", "flyleaf")]
        spreads = [p for p in plan[2:-1] if p not in specialty_sheets]
        mid_budget = sheet_count - len(head) - len(tail)
        mid = (specialty_sheets + spreads)[:mid_budget]
        while len(mid) < mid_budget:
            mid.append({
                "kind": "spread",
                "title": f"Spread extra {len(mid)}",
                "specialty": None,
                "chapter": chapters[len(mid) % len(chapters)] if chapters else "spread",
            })
        plan = head + mid + tail
    elif len(plan) < sheet_count:
        while len(plan) < sheet_count:
            insert_at = max(2, len(plan) - 1)
            ch = chapters[len(plan) % len(chapters)] if chapters else "spread"
            plan.insert(
                insert_at,
                {
                    "kind": "spread",
                    "title": f"Spread {len(plan)} — {ch.replace('_', ' ').title()}",
                    "specialty": None,
                    "chapter": ch,
                },
            )
    return plan


def _scenes_for_chapter(pack: EventPack, chapter: str) -> list[SceneRecipe]:
    matched = [s for s in pack.scenes if s.chapter == chapter]
    if matched:
        return matched
    # Fallback: any scenes
    return list(pack.scenes)


def _build_sheet(
    *,
    sheet_index: int,
    meta: dict[str, Any],
    pack: EventPack,
    style: str,
    canvas: BlueprintCanvas,
    salt: int,
    z_base: int,
) -> tuple[BlueprintSheet, list[BlueprintSlot]]:
    kind = meta["kind"]
    chapter = meta.get("chapter") or "spread"
    scenes = _scenes_for_chapter(pack, chapter)
    scene = scenes[(salt + sheet_index) % len(scenes)]

    # Cover / chapter prefer cover-ish scenes when available.
    if kind == "cover":
        cover_scenes = [s for s in pack.scenes if s.chapter == "cover"] or [s for s in pack.scenes if s.key.startswith("cover")]
        if cover_scenes:
            scene = cover_scenes[salt % len(cover_scenes)]
        elif pack.scenes:
            scene = pack.scenes[0]
    layout = _pick_layout(scene, kind, salt + sheet_index)

    slots: list[BlueprintSlot] = []
    # For multi-frame layouts on content spreads, assign different scenes per frame when possible.
    scene_pool = scenes if kind == "spread" else [scene]
    for fi, frame in enumerate(layout.frames):
        use_scene = scene_pool[(salt + sheet_index + fi) % len(scene_pool)]
        # Specialty / flyleaf / chapter keep single scene semantics.
        if kind in ("flyleaf", "transparent", "acetate", "die_cut", "chapter", "cover"):
            use_scene = scene
        # Group layouts: prefer family/group scenes on secondary frames.
        if kind == "spread" and fi > 0 and use_scene.max_faces <= 2:
            groupish = [s for s in scene_pool if s.max_faces >= 4]
            if groupish:
                use_scene = groupish[(salt + fi) % len(groupish)]
        slot = _build_slot(
            sheet_index=sheet_index,
            sheet_kind=kind,
            z_index=z_base + fi,
            frame_suffix=frame.name_suffix,
            frame_box=(frame.x, frame.y, frame.w, frame.h),
            scene=use_scene,
            pack=pack,
            style=style,
            canvas=canvas,
            layout_key=layout.key,
        )
        slots.append(slot)

    sheet = BlueprintSheet(
        sheet_index=sheet_index,
        sheet_kind=kind,
        title=meta["title"],
        specialty=meta.get("specialty"),
        chapter=chapter,
        slots=slots,
    )
    return sheet, slots


def generate_template(
    pack: EventPack,
    index: int,
    *,
    templates_per_event: int = TEMPLATES_PER_EVENT,
) -> BlueprintData:
    """index is 1..N."""
    style = STYLES[(index - 1) % len(STYLES)]
    profile = SHEET_PROFILES[(index - 1) % len(SHEET_PROFILES)]
    size = profile["sizes"][(index - 1) % len(profile["sizes"])]
    orientation = "Landscape" if not size.endswith("12x12") else "Square"
    if orientation == "Square":
        orientation = "Landscape"
    canvas = _canvas_for_size(size, orientation)
    template_id = library_template_id(pack.key, index)
    style_type = f"{style} · {profile['label']} #{index:02d}"
    salt = index * 17 + len(pack.key)

    plan = _sheet_plan(int(profile["sheet_count"]), pack.chapters, salt)
    sheets: list[BlueprintSheet] = []
    flat_slots: list[BlueprintSlot] = []
    z = 0
    for si, meta in enumerate(plan):
        sheet, slots = _build_sheet(
            sheet_index=si,
            meta=meta,
            pack=pack,
            style=style,
            canvas=canvas,
            salt=salt,
            z_base=z,
        )
        z += max(len(slots), 1)
        sheets.append(sheet)
        flat_slots.extend(slots)

    # Overlap map (simple AABB on flattened slots)
    for i, a in enumerate(flat_slots):
        overs: list[str] = []
        ax2, ay2 = a.bbox.x + a.bbox.w, a.bbox.y + a.bbox.h
        # Only check slots on same sheet
        a_sheet = a.slot_brief.sheet_index if a.slot_brief else None
        for j, b in enumerate(flat_slots):
            if i == j:
                continue
            b_sheet = b.slot_brief.sheet_index if b.slot_brief else None
            if a_sheet != b_sheet:
                continue
            bx2, by2 = b.bbox.x + b.bbox.w, b.bbox.y + b.bbox.h
            if a.bbox.x < bx2 and ax2 > b.bbox.x and a.bbox.y < by2 and ay2 > b.bbox.y:
                overs.append(b.slot_name)
        a.overlaps_with = overs

    return BlueprintData(
        template_id=template_id,
        event_type=pack.event_type,
        orientation=orientation,
        sheet_size=size,
        style_type=style_type,
        canvas=canvas,
        slots=flat_slots,
        sheets=sheets,
        instruction_convention_version="atu-slot-brief-v1",
        library_key=f"{pack.key}-{index:02d}",
        sheet_count=len(sheets),
        style_family=style_family_for(style),
        resolution_dpi=300,
        color_mode="RGB",
        bit_depth=8,
    )


def generate_event_library(
    event_key: str,
    *,
    count: int = TEMPLATES_PER_EVENT,
) -> list[BlueprintData]:
    pack = EVENT_PACKS[event_key]
    return [generate_template(pack, i, templates_per_event=count) for i in range(1, count + 1)]


def _write_preview_note(path: Path, title: str) -> None:
    path.write_text(
        f"# Programmatic template\n\n{title}\n\n"
        "Replace template.psd.placeholder with a real PSD using psd_layer_names.txt.\n",
        encoding="utf-8",
    )


def _layer_manifest(bp: BlueprintData) -> str:
    lines = [
        f"# {bp.event_type} — {bp.style_type}",
        f"# sheets={bp.sheet_count} slots={len(bp.slots)} convention={bp.instruction_convention_version}",
        "",
    ]
    for sheet in bp.sheets:
        lines.append(f"## sheet {sheet.sheet_index:02d} [{sheet.sheet_kind}] {sheet.title}")
        for slot in sheet.slots:
            raw = slot.slot_brief.raw_layer_name if slot.slot_brief else slot.slot_name
            lines.append(raw or slot.slot_name)
        lines.append("")
    return "\n".join(lines)


def write_template_fixture(bp: BlueprintData, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    blueprint_path = out_dir / "blueprint.json"
    meta_path = out_dir / "meta.json"
    layers_path = out_dir / "psd_layer_names.txt"
    placeholder = out_dir / "template.psd.placeholder"

    payload = bp.model_dump(mode="json")
    # Compact JSON — 650 templates × multi-sheet would be huge with indent.
    blueprint_path.write_text(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    layers_path.write_text(_layer_manifest(bp), encoding="utf-8")
    _write_preview_note(placeholder, bp.style_type)

    specialty_sheets = [
        {"index": s.sheet_index, "kind": s.sheet_kind, "specialty": s.specialty, "title": s.title}
        for s in bp.sheets
        if s.sheet_kind in ("flyleaf", "transparent", "acetate", "die_cut", "chapter")
        or s.specialty
    ]
    meta = {
        "id": bp.template_id,
        "key": bp.library_key,
        "event_type": bp.event_type,
        "event_type_slug": bp.library_key.split("-")[0] if bp.library_key else None,
        "role_pack_slug": EVENT_PACKS[
            next(k for k, p in EVENT_PACKS.items() if p.event_type == bp.event_type)
        ].role_pack_slug,
        "orientation": bp.orientation,
        "sheet_size": bp.sheet_size,
        "style_type": bp.style_type,
        "style_family": bp.style_family,
        "resolution_dpi": bp.resolution_dpi,
        "color_mode": bp.color_mode,
        "bit_depth": bp.bit_depth,
        "title": f"LIBRARY — {bp.event_type} — {bp.style_type}",
        "sheet_count": bp.sheet_count,
        "slot_count": len(bp.slots),
        "specialty_sheets": specialty_sheets,
        "source": "template_library_generator",
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def generate_all_library(
    root: Path,
    *,
    count_per_event: int = TEMPLATES_PER_EVENT,
    events: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Materialize fixtures under fixtures/template_library/<event>/<key>/."""
    keys = events or EVENT_KEYS
    catalog: dict[str, Any] = {
        "version": "1.0",
        "convention": "atu-slot-brief-v1",
        "templates_per_event_target": count_per_event,
        "events": {},
        "totals": {"events": 0, "templates": 0, "sheets": 0, "slots": 0},
    }
    total_templates = 0
    total_sheets = 0
    total_slots = 0

    for event_key in keys:
        pack = EVENT_PACKS[event_key]
        event_dir = root / event_key
        event_dir.mkdir(parents=True, exist_ok=True)
        entries: list[dict[str, Any]] = []
        for bp in generate_event_library(event_key, count=count_per_event):
            folder = event_dir / (bp.library_key or bp.template_id)
            meta = write_template_fixture(bp, folder)
            entries.append(
                {
                    "id": bp.template_id,
                    "key": bp.library_key,
                    "style_type": bp.style_type,
                    "style_family": bp.style_family,
                    "sheet_size": bp.sheet_size,
                    "resolution_dpi": bp.resolution_dpi,
                    "bit_depth": bp.bit_depth,
                    "sheet_count": bp.sheet_count,
                    "slot_count": len(bp.slots),
                    "path": str(folder.relative_to(root)),
                }
            )
            total_templates += 1
            total_sheets += int(bp.sheet_count or 0)
            total_slots += len(bp.slots)

        event_summary = {
            "event_type": pack.event_type,
            "role_pack_slug": pack.role_pack_slug,
            "template_count": len(entries),
            "templates": entries,
        }
        (event_dir / "event_catalog.json").write_text(
            json.dumps(event_summary, indent=2), encoding="utf-8"
        )
        catalog["events"][event_key] = {
            "event_type": pack.event_type,
            "role_pack_slug": pack.role_pack_slug,
            "template_count": len(entries),
            "sheet_count_sum": sum(e["sheet_count"] or 0 for e in entries),
            "slot_count_sum": sum(e["slot_count"] for e in entries),
        }

    catalog["totals"] = {
        "events": len(keys),
        "templates": total_templates,
        "sheets": total_sheets,
        "slots": total_slots,
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "catalog.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    return catalog


__all__ = [
    "EVENT_KEYS",
    "generate_all_library",
    "generate_event_library",
    "generate_template",
    "library_template_id",
    "write_template_fixture",
]
