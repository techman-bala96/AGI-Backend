"""Deterministic spread catalog: one Gambit PSD per event, look, orientation, and size.

Identifiers are UUID5 so the API can rebuild a template without a database row.
Slot people, counts, Required/Optional, and shot type are chosen from that
event's scene pack — a candid birthday spread never receives a thaali brief.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from app.template_library.events import EVENT_PACKS, EventPack, SceneRecipe
from app.template_library.role_registry import human_slot_label, roles_allowed
from app.template_library.print_spec import (
    BIT_DEPTH,
    COLOR_MODE,
    CONFIRMED_EVENTS,
    LOOK_LABELS,
    LOOKS,
    ORIENTATIONS,
    PAGE_SIZES,
    PRINT_DPI,
    SIZE_ORDER,
    TEMPLATES_PER_CELL,
    canvas_pixels,
    normalize_look,
    normalize_orientation,
    normalize_sheet_size,
)
from app.template_library.spread_layouts import build_frames, frames_to_pixels

SPREAD_UUID_NS = uuid.UUID("d4444444-4444-4444-8444-444444444444")
LIBRARY_CREATED_AT = datetime(2026, 12, 3, 0, 0, 0)
ROOT = Path(__file__).resolve().parents[2]
DRIVE_FIXTURES = ROOT / "fixtures" / "real_psd_pack"

RITUAL_TYPES = {
    "ritual",
    "thaali",
    "bangle",
    "blessing",
    "puja",
    "oonjal",
    "maalai",
    "kanyadaan",
}
_SUFFIX = "abcdefghijklmnop"


@dataclass(frozen=True)
class SpreadSlot:
    slot_name: str
    layer_name: str
    metadata: dict
    x: int
    y: int
    w: int
    h: int
    kind: str
    requirement: str
    shot_type: str


@dataclass(frozen=True)
class SpreadTemplate:
    template_id: str
    event_key: str
    event_type: str
    look: str
    look_label: str
    orientation: str
    sheet_size: str
    width: int
    height: int
    index: int
    slots: tuple[SpreadSlot, ...]
    storage_key: str

    @property
    def style_type(self) -> str:
        return f"{self.look_label} · {self.event_type} spread {self.index:02d}"


def spread_template_id(
    event_key: str,
    look: str,
    orientation: str,
    sheet_size: str,
    index: int,
) -> str:
    return str(
        uuid.uuid5(
            SPREAD_UUID_NS,
            f"agi-spread:{event_key}:{look}:{orientation}:{sheet_size}:{index:02d}",
        )
    )


def storage_key(
    event_key: str,
    look: str,
    orientation: str,
    sheet_size: str,
    index: int,
) -> str:
    return (
        f"templates/spreads/{event_key}/{look}/{orientation}/{sheet_size}/{index:02d}.psd"
    )


def _score(scene: SceneRecipe, kind: str, look: str) -> int:
    scene_type = scene.scene_type
    if kind == "detail":
        if scene.min_faces == 0 or scene.pose_type == "detail" or scene_type in {"decor", "detail"}:
            return 5
        return 0
    if kind == "ritual":
        if scene_type in RITUAL_TYPES or "ritual" in scene.key:
            return 5
        if scene.objects:
            return 2
        return 0
    if kind == "candid":
        if scene.pose_type == "candid" or scene_type in {"candid", "group"}:
            return 5
        return 1 if look == "candid" else 0
    if kind == "group":
        if "group" in scene_type or scene.max_faces >= 4:
            return 5
        return 1
    if kind == "portrait":
        if 1 <= scene.max_faces <= 3 and scene.pose_type != "candid":
            return 5
        return 1
    # hero
    if look == "candid" and scene.pose_type == "candid":
        return 5
    if scene.key.startswith("cover") or scene_type in {"couple", "portrait", "stage"}:
        return 4
    if scene.min_faces >= 1:
        return 2
    return 0


def _ranked_scenes(pack: EventPack, kind: str, look: str) -> list[SceneRecipe]:
    ranked = [scene for scene in pack.scenes if _score(scene, kind, look) > 0]
    ranked.sort(key=lambda scene: (-_score(scene, kind, look), scene.key))
    if not ranked:
        ranked = [scene for scene in pack.scenes if scene.min_faces > 0] or list(pack.scenes)
    return ranked


def _pick_scene(pack: EventPack, kind: str, look: str, salt: int) -> SceneRecipe:
    ranked = _ranked_scenes(pack, kind, look)
    return ranked[salt % len(ranked)]


def _pick_diverse_scene(
    pack: EventPack,
    kind: str,
    look: str,
    salt: int,
    used: set[tuple],
) -> SceneRecipe:
    ranked = _ranked_scenes(pack, kind, look)
    for offset in range(len(ranked)):
        scene = ranked[(salt + offset) % len(ranked)]
        if (scene.roles, scene.min_faces, scene.max_faces) not in used:
            return scene
    return ranked[salt % len(ranked)]


def _shot_type(kind: str, scene: SceneRecipe, look: str) -> str:
    if kind == "detail" or scene.min_faces == 0 or scene.pose_type == "detail":
        return "detail"
    if scene.scene_type in {"decor", "detail"} and scene.min_faces == 0:
        return "detail"
    if kind == "ritual" or scene.scene_type in RITUAL_TYPES:
        return "ritual"
    if kind == "candid" or look == "candid":
        return "candid"
    return "portrait"


def _requirement(kind: str, scene: SceneRecipe, look: str) -> str:
    if kind == "detail" or scene.min_faces == 0:
        return "optional"
    if kind in {"hero", "ritual"}:
        return "required"
    if kind == "portrait" and look != "candid":
        return "required"
    if kind == "group" and look == "traditional":
        return "required"
    return "optional"


def _instruction(scene: SceneRecipe, requirement: str, shot_type: str) -> str:
    who = ", ".join(role.replace("_", " ") for role in scene.roles) or "no people"
    if scene.min_faces == scene.max_faces:
        count = str(scene.min_faces)
    else:
        count = f"{scene.min_faces}-{scene.max_faces}"
    shot_label = "ritual moment" if shot_type == "ritual" else shot_type
    flag = "Required" if requirement == "required" else "Optional"
    base = scene.instruction.rstrip(".")
    return f"{flag} {shot_label}. {base}. People: {who}. Count {count}."


def _layer_name(slot_name: str, scene: SceneRecipe, requirement: str, shot_type: str) -> str:
    roles = "+".join(scene.roles) if scene.roles else "none"
    parts = [
        slot_name,
        f"scene={scene.scene_type}",
        f"roles={roles}",
        f"faces={scene.min_faces}-{scene.max_faces}",
        f"pose={scene.pose_type}",
        f"req={requirement}",
        f"shot={shot_type}",
        f"chapter={scene.chapter}",
    ]
    if scene.objects:
        parts.append("objects=" + "+".join(scene.objects))
    parts.append("exclude=photographer+second_shooter")
    name = "__".join(parts)
    if len(name) > 240:
        parts = [part for part in parts if not part.startswith("objects=")]
        name = "__".join(parts)
    if len(name) > 250:
        name = name[:250]
    return name


def _metadata(
    event_key: str,
    slot_name: str,
    scene: SceneRecipe,
    requirement: str,
    shot_type: str,
    instruction: str,
) -> dict:
    role_keys = list(scene.roles)
    return {
        "v": 1,
        "slot_name": slot_name,
        "label": human_slot_label(event_key, scene.chapter, role_keys, shot_type),
        "roles": role_keys,
        "roles_allowed": roles_allowed(event_key, role_keys),
        "min_faces": scene.min_faces,
        "max_faces": scene.max_faces,
        "requirement": requirement,
        "shot_type": shot_type,
        "scene_type": scene.scene_type,
        "chapter": scene.chapter,
        "pose_type": scene.pose_type,
        "objects": list(scene.objects),
        "exclude": ["photographer", "second_shooter"],
        "instruction": instruction,
    }


def _matching_still(event_key: str, subjects: tuple[str, ...], rect, shape: str, used: set[str], fold, holes):
    """A zero-face still whose detected tags include every required subject."""
    from app.template_library.cast import _fit_shape, _pool
    from app.template_library.subject_tags import covers

    slot_aspect = rect[2] / max(1, rect[3])
    fitting = []
    for candidate in _pool():
        if event_key not in candidate["events"] or candidate["id"] in used:
            continue
        if candidate["faces"] or candidate["spec"].category not in {"detail", "ritual_item", "building"}:
            continue
        if not covers(candidate["id"], subjects):
            continue
        if _fit_shape(candidate, rect, 0, fold, holes or None, shape) is None:
            continue
        image_aspect = candidate["image"].width / max(1, candidate["image"].height)
        fitting.append((abs(image_aspect - slot_aspect), candidate))
    if not fitting:
        return None
    fitting.sort(key=lambda item: item[0])
    return fitting[0][1]



def _engine_spread(event_key, look, orientation, sheet_size, index, width, height) -> SpreadTemplate | None:
    """The album engine's page for this cell, when it filled it: one distinct, chapter-correct
    photograph per window, placed by the head and shoulder gate. None leaves the older caster."""
    from app.template_library import album_engine

    try:
        cell = album_engine.fill_cell(event_key, look, orientation, sheet_size)
    except Exception:
        return None
    if index > len(cell.pages):
        return None
    page = cell.pages[index - 1]
    spread = page.spread
    if page.review is not None or (spread.width, spread.height) != (width, height):
        return None
    rows = {row["file"]: row for row in album_engine.registry()}
    fold = width / 2 if orientation == "landscape" else None
    slots: list[SpreadSlot] = []
    for order, (cat, placed) in enumerate(zip(spread.slots, page.placed)):
        row = rows.get(placed.file) or {}
        faces = len(row.get("heads") or [])
        role = cat.archetype.rsplit(":", 1)[-1]
        detail = row.get("kind") != "people"
        ritual = not detail and any(word in cat.shot_type or word in cat.chapter for word in RITUAL_TYPES)
        kind = "detail" if detail else ("ritual" if ritual else ("hero" if role == "hero" else "portrait"))
        scene = SceneRecipe(
            key=cat.chapter,
            scene_type="ritual" if ritual else cat.shot_type,
            chapter=cat.chapter,
            roles=tuple(cat.required_roles),
            min_faces=0 if detail else 1,
            max_faces=max(faces, 0 if detail else 1),
            pose_type="detail" if detail else ("candid" if look == "candid" else "posed"),
            objects=tuple(cat.subject_tags),
            instruction=f"{cat.chapter.replace('_', ' ').title()} {cat.shot_type.replace('_', ' ')}",
        )
        requirement = "optional" if detail else cat.requirement
        shot_type = _shot_type(kind, scene, look)
        slot_name = cat.slot_name if cat.slot_name not in {s.slot_name for s in slots} else f"{cat.slot_name}-{order}"
        metadata = _metadata(event_key, slot_name, scene, requirement, shot_type, _instruction(scene, requirement, shot_type))
        crosses = bool(fold is not None and cat.x < fold < cat.x + cat.w)
        metadata.update(
            {
                "category": row.get("category") or kind,
                "preview_photo": placed.file,
                "preview_crop": list(placed.crop),
                "headroom_face": placed.headroom_face,
                "role": kind,
                "archetype": cat.archetype,
                "chapter_label": cat.chapter.replace("_", " ").title(),
                "content_type": "detail" if detail else "people",
                "crosses_gutter": crosses,
                "fold_ratio": round((fold - cat.x) / cat.w, 4) if crosses else None,
                "mask": {"shape": "rect", "path": [[0, 0], [1, 0], [1, 1], [0, 1]]},
                "pattern": spread.archetype,
            }
        )
        slots.append(
            SpreadSlot(
                slot_name=slot_name,
                layer_name=_layer_name(slot_name, scene, requirement, shot_type),
                metadata=metadata,
                x=int(cat.x),
                y=int(cat.y),
                w=int(cat.w),
                h=int(cat.h),
                kind=kind,
                requirement=requirement,
                shot_type=shot_type,
            )
        )
    return SpreadTemplate(
        template_id=spread_template_id(event_key, look, orientation, sheet_size, index),
        event_key=event_key,
        event_type=EVENT_PACKS[event_key].event_type,
        look=look,
        look_label=LOOK_LABELS[look],
        orientation=orientation,
        sheet_size=sheet_size,
        width=width,
        height=height,
        index=index,
        slots=tuple(slots),
        storage_key=storage_key(event_key, look, orientation, sheet_size, index),
    )

def build_spread(
    event_key: str,
    look: str,
    orientation: str,
    sheet_size: str,
    index: int,
) -> SpreadTemplate:
    if event_key not in EVENT_PACKS:
        raise KeyError(event_key)
    if look not in LOOKS:
        raise KeyError(look)
    if not 1 <= index <= TEMPLATES_PER_CELL:
        raise ValueError(f"index must be 1..{TEMPLATES_PER_CELL}")
    pack = EVENT_PACKS[event_key]
    width, height = canvas_pixels(sheet_size, orientation)
    engine = _engine_spread(event_key, look, orientation, sheet_size, index, width, height)
    if engine is not None:
        return engine
    from app.template_library.cast import assign_cell, kind_for

    cast = assign_cell(event_key, look, width, height)[index - 1]
    if cast and cast[0].get("rect"):
        pixels = [(*photo["rect"], "open") for photo in cast]
    else:
        frames = build_frames(event_key, look, orientation, width / height, index)
        pixels = frames_to_pixels(frames, width, height)
    slots: list[SpreadSlot] = []
    used_names: set[str] = set()
    used_photos: set[str] = set()
    for order, ((x, y, w, h, _kind), photo) in enumerate(zip(pixels, cast)):
        scene_key = photo["scenes"][event_key]
        scene = (
            next((item for item in pack.scenes if item.key == scene_key), None)
            or next((item for item in pack.scenes if scene_key in item.key), None)
            or pack.scenes[0]
        )
        kind = kind_for(photo["spec"].category, look)
        requirement = _requirement(kind, scene, look)
        shot_type = _shot_type(kind, scene, look)
        suffix = _SUFFIX[order] if order < len(_SUFFIX) else str(order)
        slot_name = f"slot-{scene.chapter}-{scene.key}-{suffix}"
        while slot_name in used_names:
            slot_name = f"{slot_name}-2"
        used_names.add(slot_name)
        instruction = _instruction(scene, requirement, shot_type)
        metadata = _metadata(event_key, slot_name, scene, requirement, shot_type, instruction)
        metadata["category"] = photo["spec"].category
        metadata["preview_photo"] = photo["id"]
        metadata["role"] = photo.get("role") or kind
        metadata["archetype"] = photo.get("archetype")
        metadata["fill_score"] = photo.get("fill_score")
        metadata["subject_gaps"] = list(photo.get("subject_gaps") or [])
        if photo.get("contain"):
            metadata["contain"] = True
        if photo.get("chapter_key"):
            from app.template_library.stories import STORIES

            chapter_obj = next(
                (item for item in STORIES[event_key] if item.key == photo["chapter_key"]),
                None,
            )
            metadata["chapter"] = photo["chapter_key"]
            metadata["chapter_label"] = photo.get("chapter_label") or photo["chapter_key"]
            metadata["content_type"] = photo.get("content_type") or (
                chapter_obj.content_type if chapter_obj else photo["spec"].category
            )
            from app.template_library.subject_tags import covers, detected_tags

            subjects = tuple(photo.get("required_subjects") or ())
            if (
                not subjects
                and chapter_obj
                and chapter_obj.subjects
                and not photo["faces"]
                and covers(photo["id"], chapter_obj.subjects)
            ):
                subjects = chapter_obj.subjects
            if subjects:

                metadata["required_subjects"] = list(subjects)
                metadata["detected_subjects"] = list(detected_tags(photo["id"]))
                metadata["subject_match"] = "pass" if covers(photo["id"], subjects) else "fail"
            used_photos.add(photo["id"])
        else:
            from app.template_library.stories import chapter_for, content_for

            used_chapters = {slot.metadata.get("chapter") for slot in slots}
            chapter = chapter_for(
                event_key,
                index,
                photo["spec"].category,
                len(photo["faces"]),
                {key for key in used_chapters if key},
            )
            metadata["chapter"] = chapter.key
            metadata["chapter_label"] = chapter.label
            metadata["content_type"] = content_for(photo["spec"].category, len(photo["faces"]))
            subjects = tuple(chapter.subjects)
            if subjects:
                from app.template_library.subject_tags import covers, detected_tags

                metadata["required_subjects"] = list(subjects)
                if covers(photo["id"], subjects) and not photo["faces"]:
                    metadata["subject_match"] = "pass"
                    metadata["detected_subjects"] = list(detected_tags(photo["id"]))
                    used_photos.add(photo["id"])
                else:
                    metadata["subject_gaps"] = list(metadata.get("subject_gaps") or []) + [
                        {"chapter": chapter.key, "required_subjects": list(subjects)}
                    ]
                    continue
            else:
                used_photos.add(photo["id"])
        fold = width / 2 if orientation == "landscape" else None
        crosses = bool(fold is not None and x < fold < x + w)
        metadata["crosses_gutter"] = crosses
        metadata["fold_ratio"] = round((fold - x) / w, 4) if crosses else None
        from app.placement import mask_path
        from app.template_library.compound import cutouts_for, union_parts

        shape = photo.get("shape") or "rect"
        aspect = w / max(1, h)
        holes = cutouts_for([(px, py, pw, ph) for px, py, pw, ph, _kind in pixels], order)
        parts = union_parts((x, y, w, h), width)
        metadata["mask"] = {"shape": shape, "path": mask_path(shape, aspect=aspect)}
        if parts:
            metadata["compound"] = {
                "group_id": f"union-{index}",
                "op": "union",
                "photo_mode": "one",
                "parts": parts,
                "seam": {"axis": "x", "at": width // 2, "margin": 0.045},
            }
        elif holes:
            metadata["compound"] = {
                "group_id": f"subtract-{index}-{order}",
                "op": "subtract",
                "photo_mode": "one",
                "cutouts": [[round(v, 4) for v in hole] for hole in holes],
            }
            metadata["cutouts"] = metadata["compound"]["cutouts"]
        slots.append(
            SpreadSlot(
                slot_name=slot_name,
                layer_name=_layer_name(slot_name, scene, requirement, shot_type),
                metadata=metadata,
                x=x,
                y=y,
                w=w,
                h=h,
                kind=kind,
                requirement=requirement,
                shot_type=shot_type,
            )
        )
    capsules = [slot for slot in slots if (slot.metadata.get("mask") or {}).get("shape") == "capsule"]
    if len(capsules) >= 2:
        for slot in capsules:
            if slot.metadata.get("compound", {}).get("op") == "union":
                continue
            slot.metadata["compound"] = {
                "group_id": f"stepped-{index}",
                "op": "separate",
                "photo_mode": "per_part",
                "shape": "capsule",
            }
    return SpreadTemplate(
        template_id=spread_template_id(event_key, look, orientation, sheet_size, index),
        event_key=event_key,
        event_type=pack.event_type,
        look=look,
        look_label=LOOK_LABELS[look],
        orientation=orientation,
        sheet_size=sheet_size,
        width=width,
        height=height,
        index=index,
        slots=tuple(slots),
        storage_key=storage_key(event_key, look, orientation, sheet_size, index),
    )


def iter_cells():
    for event_key in CONFIRMED_EVENTS:
        for look in LOOKS:
            for orientation in ORIENTATIONS:
                for sheet_size in SIZE_ORDER:
                    yield event_key, look, orientation, sheet_size


def cell_count() -> int:
    return len(CONFIRMED_EVENTS) * len(LOOKS) * len(ORIENTATIONS) * len(SIZE_ORDER)


def library_total() -> int:
    return cell_count() * TEMPLATES_PER_CELL


@lru_cache(maxsize=1)
def template_index() -> dict[str, tuple[str, str, str, str, int]]:
    index: dict[str, tuple[str, str, str, str, int]] = {}
    for event_key, look, orientation, sheet_size in iter_cells():
        for number in range(1, TEMPLATES_PER_CELL + 1):
            index[spread_template_id(event_key, look, orientation, sheet_size, number)] = (
                event_key,
                look,
                orientation,
                sheet_size,
                number,
            )
    return index


def get_spread(template_id: str) -> SpreadTemplate | None:
    spec = template_index().get(template_id)
    if spec is None:
        return None
    return build_spread(*spec)


def _event_key(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    key = raw.lower().replace(" ", "_")
    if key in EVENT_PACKS:
        return key
    for pack_key, pack in EVENT_PACKS.items():
        if pack.event_type.lower() == raw.lower():
            return pack_key
    return None


def query_spreads(
    *,
    event_type: str | None = None,
    look: str | None = None,
    orientation: str | None = None,
    sheet_size: str | None = None,
    resolution_dpi: int | None = None,
    bit_depth: int | None = None,
    color_mode: str | None = None,
    limit: int | None = None,
) -> list[SpreadTemplate]:
    if resolution_dpi not in (None, PRINT_DPI):
        return []
    if bit_depth not in (None, BIT_DEPTH):
        return []
    if color_mode not in (None, COLOR_MODE, COLOR_MODE.lower()):
        return []
    event_filter = _event_key(event_type) if event_type else None
    if event_type and event_filter is None:
        return []
    look_filter = normalize_look(look) if look else None
    orientation_filter = normalize_orientation(orientation) if orientation else None
    size_filter = normalize_sheet_size(sheet_size) if sheet_size else None
    found: list[SpreadTemplate] = []
    for event_key, cell_look, cell_orientation, cell_size in iter_cells():
        if event_filter and event_key != event_filter:
            continue
        if look_filter and cell_look != look_filter:
            continue
        if orientation_filter and cell_orientation != orientation_filter:
            continue
        if size_filter and cell_size != size_filter:
            continue
        for number in range(1, TEMPLATES_PER_CELL + 1):
            found.append(build_spread(event_key, cell_look, cell_orientation, cell_size, number))
            if limit is not None and len(found) >= limit:
                return found
    return found


def catalog_summary() -> dict:
    matrix: dict = {}
    for event_key, look, orientation, sheet_size in iter_cells():
        width, height = canvas_pixels(sheet_size, orientation)
        matrix.setdefault(event_key, {}).setdefault(look, {}).setdefault(orientation, {})[sheet_size] = {
            "templates": TEMPLATES_PER_CELL,
            "resolution_dpi": PRINT_DPI,
            "bit_depth": BIT_DEPTH,
            "color_mode": COLOR_MODE,
            "canvas_px": [width, height],
        }
    sizes = []
    for label in SIZE_ORDER:
        short_in, long_in = PAGE_SIZES[label]
        landscape = canvas_pixels(label, "landscape")
        portrait = canvas_pixels(label, "portrait")
        sizes.append(
            {
                "sheet_size": label,
                "short_in": short_in,
                "long_in": long_in,
                "landscape_px": list(landscape),
                "portrait_px": list(portrait),
                "dpi": PRINT_DPI,
            }
        )
    drive = load_drive_catalog()
    return {
        "product": "Album Generation Intelligence",
        "pack": "spread-library-v1",
        "templates_per_cell": TEMPLATES_PER_CELL,
        "events": list(CONFIRMED_EVENTS),
        "looks": [{"key": key, "label": LOOK_LABELS[key]} for key in LOOKS],
        "orientations": list(ORIENTATIONS),
        "filter_order": ["orientation", "sheet_size", "resolution_dpi", "bit_depth", "event_type", "style_family"],
        "resolution_dpi": PRINT_DPI,
        "bit_depth": BIT_DEPTH,
        "color_mode": COLOR_MODE,
        "sizes": sizes,
        "cells": cell_count(),
        "library_templates": library_total(),
        "drive_templates": drive.get("template_count", 0),
        "storage_prefix": "templates/spreads/",
        "matrix": matrix,
        "drive": drive.get("samples", []),
    }


def load_drive_catalog() -> dict:
    path = DRIVE_FIXTURES / "catalog.json"
    if not path.exists():
        return {"template_count": 0, "samples": []}
    return json.loads(path.read_text(encoding="utf-8"))


def drive_template_ids() -> dict[str, dict]:
    catalog = load_drive_catalog()
    return {sample["id"]: sample for sample in catalog.get("samples") or []}


def load_drive_blueprint(template_id: str) -> dict | None:
    sample = drive_template_ids().get(template_id)
    if not sample:
        return None
    path = DRIVE_FIXTURES / sample["key"] / "blueprint.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
