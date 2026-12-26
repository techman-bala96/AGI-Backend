"""Keep a whole object inside its frame, and do not scale a file past its pixels.

Print sheets are 300 dpi. A 1024-pixel still is about 3.4 inches. Placing it
in a larger slot stretches it and softens it, so that placement is refused.
The crop is the whole file whenever a tighter crop would cut the subject box.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.placement import Crop
from app.template_library.subject_tags import tag_table

_BOX_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "spread_library" / "subject_boxes.json"

PRINT_DPI = 300
# The subject must sit at least this far inside the frame, as a fraction of the frame.
MARGIN = 0.05


@lru_cache(maxsize=1)
def _stored_boxes() -> dict:
    if not _BOX_PATH.exists():
        return {}
    return json.loads(_BOX_PATH.read_text(encoding="utf-8"))


def subject_box(file_name: str, image) -> tuple[int, int, int, int]:
    record = _stored_boxes().get(file_name) or (tag_table().get(file_name) or {}).get("subject_box") or {}
    if {"x", "y", "w", "h"} <= set(record):
        return int(record["x"]), int(record["y"]), int(record["w"]), int(record["h"])
    return 0, 0, image.width, image.height


def box_inside(crop: Crop, box: tuple[int, int, int, int]) -> bool:
    x, y, w, h = box
    return crop.x <= x and crop.y <= y and crop.x + crop.w >= x + w - 1 and crop.y + crop.h >= y + h - 1


def margin_fraction(crop: Crop, box: tuple[int, int, int, int]) -> float:
    """Smallest gap from the subject box to the crop edge, as a fraction of the crop."""
    x, y, w, h = box
    if crop.w < 1 or crop.h < 1 or not box_inside(crop, box):
        return 0.0
    left = (x - crop.x) / crop.w
    top = (y - crop.y) / crop.h
    right = (crop.x + crop.w - (x + w)) / crop.w
    bottom = (crop.y + crop.h - (y + h)) / crop.h
    return max(0.0, min(left, top, right, bottom))


def effective_dpi(source_w: int, source_h: int, slot_w: int, slot_h: int) -> float:
    """Dots of the source file per inch of the printed slot. Above 300 means a downscale."""
    if slot_w < 1 or slot_h < 1 or source_w < 1 or source_h < 1:
        return 0.0
    return min(source_w / slot_w, source_h / slot_h) * PRINT_DPI


def needs_whole_object(photo: dict) -> bool:
    """Object files that must be shown whole and never enlarged past their pixels."""
    if photo["faces"]:
        return False
    name = photo["id"]
    return name.startswith("gen-object") or "bangle-tray" in name or name.startswith("gen-hard-lowres")


def fit_whole_object(photo: dict, rect: tuple[int, int, int, int], sheet_w: int, sheet_h: int):
    """A frame no larger than the file, showing the entire subject box.

    Returns (rect, crop) or None when the slot would have to upscale the file.
    """
    image = photo["image"]
    box = subject_box(photo["id"], image)
    crop = Crop(0, 0, image.width, image.height)
    if not box_inside(crop, box):
        return None
    # The file's own border is the margin. A tighter crop would cut the object.
    if margin_fraction(crop, box) < MARGIN - 0.01:
        return None
    aspect = image.width / max(1, image.height)
    max_w = min(rect[2], image.width)
    max_h = min(rect[3], image.height)
    if max_w / max(1, max_h) > aspect:
        frame_h = max(1, max_h)
        frame_w = max(1, int(round(frame_h * aspect)))
    else:
        frame_w = max(1, max_w)
        frame_h = max(1, int(round(frame_w / aspect)))
    if frame_w > rect[2] or frame_h > rect[3]:
        return None
    if effective_dpi(image.width, image.height, frame_w, frame_h) < PRINT_DPI - 0.5:
        return None
    x = rect[0] + max(0, (rect[2] - frame_w) // 2)
    y = rect[1] + max(0, (rect[3] - frame_h) // 2)
    x = max(0, min(x, sheet_w - frame_w))
    y = max(0, min(y, sheet_h - frame_h))
    return (x, y, frame_w, frame_h), crop
