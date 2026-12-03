"""Checks that apply to an admin PSD and, later, to an album filled from it.

Upload checks are structural: the canvas, the resolution, parsed slots, and masks.
Fill checks are the same rules as the built-in library: no duplicate photograph,
required subjects present, no head cut, and a whole object not cropped through.
"""
from __future__ import annotations

from .template_set_catalog import PRINT_DPI, canvas_pixels


def structural_problems(blueprint: dict, category: dict[str, str]) -> list[str]:
    problems: list[str] = []
    canvas = blueprint.get("canvas") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    expected_w, expected_h = canvas_pixels(category["size"], category["orientation"])
    if (width, height) != (expected_w, expected_h):
        problems.append(
            f"canvas is {width}x{height}, category {category['size']} {category['orientation']} requires {expected_w}x{expected_h}"
        )
    if width and height:
        wide = width >= height
        if category["orientation"] == "landscape" and not wide:
            problems.append("orientation is portrait but the category is landscape")
        if category["orientation"] == "portrait" and wide:
            problems.append("orientation is landscape but the category is portrait")
    dpi = blueprint.get("resolution_dpi")
    if dpi is None:
        problems.append("resolution dpi is missing from the PSD")
    elif int(dpi) != PRINT_DPI:
        problems.append(f"resolution dpi is {dpi}, category target is {PRINT_DPI}")
    slots = list(blueprint.get("slots") or [])
    if not slots:
        problems.append("no slots parsed from layer names or the AGIb block")
    names: set[str] = set()
    for slot in slots:
        name = str(slot.get("slot_name") or "").strip()
        if not name:
            problems.append("a slot has no name")
            continue
        if name in names:
            problems.append(f"duplicate slot name {name}")
        names.add(name)
        bbox = slot.get("bbox") or {}
        sw, sh = int(bbox.get("w") or 0), int(bbox.get("h") or 0)
        if sw < 1 or sh < 1:
            problems.append(f"slot {name} has an empty frame")
        mask = str(slot.get("mask_type") or "")
        if mask == "vector" and not slot.get("vector_path"):
            problems.append(f"slot {name} has a broken vector mask")
        if not slot.get("mask_path") and mask not in {"vector", "raster", "alpha"}:
            problems.append(f"slot {name} has no mask")
        brief = slot.get("slot_brief") or {}
        requirement = brief.get("requirement")
        if requirement is not None and requirement not in {"required", "optional"}:
            problems.append(f"slot {name} requirement {requirement} is not required or optional")
        for other in slot.get("overlaps_with") or []:
            if other not in names and other not in {str(item.get("slot_name")) for item in slots}:
                problems.append(f"compound slot {name} names missing slot {other}")
        if _claims_fold(slot) and width and not _crosses_fold(bbox, width, height):
            problems.append(f"slot {name} is marked as crossing the fold but the frame does not")
    return problems


def _claims_fold(slot: dict) -> bool:
    brief = slot.get("slot_brief") or {}
    text = " ".join(
        str(part or "")
        for part in (brief.get("free_text"), slot.get("instruction_text"), brief.get("shot_type"))
    ).lower()
    return "fold" in text


def _crosses_fold(bbox: dict, width: int, height: int) -> bool:
    x, y = int(bbox.get("x") or 0), int(bbox.get("y") or 0)
    w, h = int(bbox.get("w") or 0), int(bbox.get("h") or 0)
    if width >= height:
        mid = width / 2
        return x < mid < x + w
    mid = height / 2
    return y < mid < y + h


def filled_problems(assignments: list[dict]) -> list[str]:
    """Photo-level gate for one filled admin set.

    Each assignment may include image_id, required_objects, detected_labels,
    face_boxes as x,y,w,h in the source image, and crop as x,y,w,h in that image.
    A whole-object slot sets whole_object true and object_box.
    """
    problems: list[str] = []
    seen: dict[str, str] = {}
    for item in assignments:
        slot = str(item.get("slot_id") or "")
        image_id = item.get("image_id")
        if item.get("requirement") == "required" and not image_id:
            problems.append(f"slot {slot} is required and empty")
        if image_id:
            key = str(image_id)
            if key in seen:
                problems.append(f"duplicate photo {key} in {seen[key]} and {slot}")
            else:
                seen[key] = slot
        required = [str(label) for label in (item.get("required_objects") or [])]
        detected = {str(label) for label in (item.get("detected_labels") or [])}
        missing = [label for label in required if label not in detected]
        if missing:
            problems.append(f"slot {slot} missing subject {', '.join(missing)}")
        crop = item.get("crop")
        for face in item.get("face_boxes") or []:
            if crop and not _box_inside(crop, face, margin=0.0):
                problems.append(f"slot {slot} cuts a head")
                break
        if item.get("whole_object"):
            box = item.get("object_box")
            if crop and box and not _box_inside(crop, box, margin=0.04):
                problems.append(f"slot {slot} crops through the object")
            elif item.get("whole_object") and not box:
                problems.append(f"slot {slot} whole object was not verified")
    return problems


def _box_inside(crop: dict, box: dict, margin: float) -> bool:
    cx, cy = float(crop.get("x") or 0), float(crop.get("y") or 0)
    cw, ch = float(crop.get("w") or 0), float(crop.get("h") or 0)
    bx, by = float(box.get("x") or 0), float(box.get("y") or 0)
    bw, bh = float(box.get("w") or 0), float(box.get("h") or 0)
    pad_x = margin * cw
    pad_y = margin * ch
    return (
        bx >= cx + pad_x
        and by >= cy + pad_y
        and bx + bw <= cx + cw - pad_x
        and by + bh <= cy + ch - pad_y
    )
