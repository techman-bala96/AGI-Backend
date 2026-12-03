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
    size_name = f"{category['orientation']} {category['size']}"
    if (width, height) != (expected_w, expected_h):
        problems.append(
            f"The canvas is {width} by {height} pixels. A {size_name} spread has to be {expected_w} by {expected_h} pixels. Resize the Photoshop document to that size and upload it again."
        )
    if width and height:
        wide = width >= height
        if category["orientation"] == "landscape" and not wide:
            problems.append("This file is portrait, but the set is landscape. Rotate the canvas to landscape and upload it again.")
        if category["orientation"] == "portrait" and wide:
            problems.append("This file is landscape, but the set is portrait. Rotate the canvas to portrait and upload it again.")
    dpi = blueprint.get("resolution_dpi")
    if dpi is None:
        problems.append("The PSD does not say how many dpi it is. Set the document to 300 dpi and upload it again.")
    elif int(dpi) != PRINT_DPI:
        problems.append(
            f"The PSD is {dpi} dpi. Print templates have to be {PRINT_DPI} dpi. Change the resolution to {PRINT_DPI} dpi and upload it again."
        )
    slots = list(blueprint.get("slots") or [])
    if not slots:
        problems.append("No photo slots were found. Name each slot layer, or store the slots in the AGIb block, and upload the PSD again.")
    names: set[str] = set()
    for slot in slots:
        name = str(slot.get("slot_name") or "").strip()
        if not name:
            problems.append("A slot has no name. Name the layer and upload the PSD again.")
            continue
        if name in names:
            problems.append(f"Two slots are both named {name}. Give each slot its own name and upload the file again.")
        names.add(name)
        bbox = slot.get("bbox") or {}
        sw, sh = int(bbox.get("w") or 0), int(bbox.get("h") or 0)
        if sw < 1 or sh < 1:
            problems.append(f"Slot {name} has no area. Give that layer a frame and upload the file again.")
        mask = str(slot.get("mask_type") or "")
        if mask == "vector" and not slot.get("vector_path"):
            problems.append(f"Slot {name} has a broken vector mask. Rebuild that mask in Photoshop and upload the file again.")
        if not slot.get("mask_path") and mask not in {"vector", "raster", "alpha"}:
            problems.append(f"Slot {name} has no mask. Add a layer mask or a vector mask and upload the file again.")
        brief = slot.get("slot_brief") or {}
        requirement = brief.get("requirement")
        if requirement is not None and requirement not in {"required", "optional"}:
            problems.append(f"Slot {name} is marked {requirement}. Use required or optional, then upload the file again.")
        for other in slot.get("overlaps_with") or []:
            if other not in names and other not in {str(item.get("slot_name")) for item in slots}:
                problems.append(f"Slot {name} points at {other}, and that slot is not in the file. Add it, or remove the join, and upload again.")
        if _claims_fold(slot) and width and not _crosses_fold(bbox, width, height):
            problems.append(f"Slot {name} is marked as crossing the fold, but the frame stays on one page. Extend it across the centre, or clear the fold mark, and upload again.")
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
            problems.append(f"Slot {slot} is required and empty. Place a photo there, or mark the slot optional.")
        if image_id:
            key = str(image_id)
            if key in seen:
                problems.append(f"The same picture is a duplicate photo {key} in {seen[key]} and {slot}. Use each photo only once.")
            else:
                seen[key] = slot
        required = [str(label) for label in (item.get("required_objects") or [])]
        detected = {str(label) for label in (item.get("detected_labels") or [])}
        missing = [label for label in required if label not in detected]
        if missing:
            problems.append(f"Slot {slot} is missing subject {', '.join(missing)}. Use a photo that shows it.")
        crop = item.get("crop")
        for face in item.get("face_boxes") or []:
            if crop and not _box_inside(crop, face, margin=0.0):
                problems.append(f"Slot {slot} cuts a head. Pull the crop back so the whole head stays inside the window.")
                break
        if item.get("whole_object"):
            box = item.get("object_box")
            if crop and box and not _box_inside(crop, box, margin=0.04):
                problems.append(f"Slot {slot} crops through the object. Show the whole object inside the window.")
            elif item.get("whole_object") and not box:
                problems.append(f"Slot {slot} needs the whole object, and that was not verified. Frame the object fully and fill the slot again.")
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
