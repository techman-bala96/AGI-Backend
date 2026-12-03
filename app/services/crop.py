"""Head-and-shoulders-safe crops for album windows.

A window may never cut a person. Every face in the photograph either sits wholly
outside the window or keeps its whole head (with headroom), its chin room and both
shoulders' width inside it. When no window of the slot's shape can do that, the
answer is None and the caller picks another photograph, or shows this one whole
(contain) and flags the slot for review.
"""
from __future__ import annotations

# Measured in face heights / widths so every size of face compares.
HAIR_ABOVE_FACE = 0.60   # hair and crown above the detected face box
HEADROOM = 0.10          # paper above the crown
CHIN_ROOM = 0.60         # room below the chin
SHOULDER = 0.50          # each shoulder past the face box
SUBJECT_SHARE = 0.10     # faces smaller than this share of the largest are specks, not people
NARROW_PEOPLE_PER_ASPECT = 4.0


def _people(face_bboxes):
    boxes = [tuple(float(v) for v in box[:4]) for box in face_bboxes or [] if len(box) >= 4]
    boxes = [b for b in boxes if b[2] > b[0] and b[3] > b[1]]
    if not boxes:
        return []
    largest = max((b[2] - b[0]) * (b[3] - b[1]) for b in boxes)
    return [b for b in boxes if (b[2] - b[0]) * (b[3] - b[1]) >= SUBJECT_SHARE * largest]


def _need(box):
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return (x1 - SHOULDER * w, y1 - (HAIR_ABOVE_FACE + HEADROOM) * h, x2 + SHOULDER * w, y2 + CHIN_ROOM * h)


def people_cap(aspect: float) -> int:
    """How many people a window of this shape may be asked to hold whole."""
    if aspect >= 1.0:
        return 10**6
    return max(2, int(aspect * NARROW_PEOPLE_PER_ASPECT))


def crop_cuts_people(crop_px, face_bboxes) -> bool:
    """True when the window (x, y, w, h in pixels) slices anyone."""
    cx, cy, cw, ch = crop_px
    shown = 0
    for box in _people(face_bboxes):
        left, top, right, bottom = _need(box)
        fx1, fy1, fx2, fy2 = box
        outside = fx2 <= cx or fx1 >= cx + cw or fy2 <= cy or fy1 >= cy + ch
        hair_top = fy1 - HAIR_ABOVE_FACE * (fy2 - fy1)
        wholly_out = outside and (box[2] + SHOULDER * (fx2 - fx1) <= cx or box[0] - SHOULDER * (fx2 - fx1) >= cx + cw or hair_top >= cy + ch)
        if wholly_out:
            continue
        if outside:
            return True
        shown += 1
        if left < cx - 0.5 or right > cx + cw + 0.5 or top < cy - 0.5 or bottom > cy + ch + 0.5:
            return True
    return shown > people_cap(cw / max(1.0, ch))


class SmartCropService:
    @staticmethod
    def calculate_crop(image_meta: dict, face_bboxes: list, slot_aspect_ratio: float):
        """Normalised [x, y, w, h] at exactly the slot's aspect, or None when every
        window of that shape would cut a person."""
        img_w = float(image_meta["width"])
        img_h = float(image_meta["height"])
        aspect = float(slot_aspect_ratio or 1.0)
        if img_w <= 0 or img_h <= 0 or aspect <= 0:
            return None
        if img_w / img_h > aspect:
            full_w, full_h = img_h * aspect, img_h
        else:
            full_w, full_h = img_w, img_w / aspect
        people = _people(face_bboxes)
        if not people:
            return [(img_w - full_w) / 2 / img_w, (img_h - full_h) / 2 / img_h, full_w / img_w, full_h / img_h]

        needs = [_need(b) for b in people]
        left = min(n[0] for n in needs)
        top = min(n[1] for n in needs)
        right = max(n[2] for n in needs)
        bottom = max(n[3] for n in needs)
        if left < 0 or top < 0 or right > img_w or bottom > img_h:
            # The file itself already cuts someone's head or shoulders: no window can fix it.
            return None
        scale = max((right - left) / full_w, (bottom - top) / full_h)
        if scale > 1.0:
            return None
        # A little air around the people, never a centre cut.
        scale = min(1.0, max(scale * 1.12, 0.55))
        cw, ch = full_w * scale, full_h * scale
        cx = min(max(0.0, (left + right) / 2 - cw / 2), img_w - cw)
        cx = min(max(cx, right - cw), left)
        cy = min(max(0.0, top - 0.04 * ch), img_h - ch)
        cy = min(max(cy, bottom - ch), top)
        crop = (cx, cy, cw, ch)
        if crop_cuts_people(crop, face_bboxes):
            return None
        return [cx / img_w, cy / img_h, cw / img_w, ch / img_h]


smart_crop_service = SmartCropService()
