"""Measure where a person's head really ends, then check a crop against it.

The face detector box stops near the eyebrows. The crown, hair, jasmine, and any
head ornament sit above it. We measure the top of the head from a person mask in a
band over the face. When no mask is available the head top is estimated as half a
face height above the box, which is never lower than the measured value would need.

A crop passes only when, for every main face:
- the whole head box is inside the crop,
- the space above the head top is at least HEADROOM_FACE x face height,
- the chin has at least CHIN_FACE x face height below it (no neck cut at the chin),
- the head box has SIDE_FACE x face width on both sides (ears, hair, earrings).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

HEADROOM_FACE = 0.10
CHIN_FACE = 0.60
SIDE_FACE = 0.20
MIN_HEAD_ABOVE_FACE = 0.40
FALLBACK_HEAD_ABOVE_FACE = 0.60
MAIN_FACE_SHARE = 0.10
SUBJECT_FACE_SHARE = 0.30
# Shoulders reach about three quarters of a face width past each side of the face box.
# A person whose face is in the window keeps both shoulders' width inside it.
SHOULDER_FACE = 0.75
# A narrow window cannot carry a crowd: at most this many people per unit of aspect
# (width / height), never fewer than two, for windows narrower than square.
PEOPLE_PER_ASPECT = 4.0
# The audit sets this False to measure the library as it was before the people gate.
STRICT_PEOPLE = True


@dataclass(frozen=True)
class Head:
    """One person's face box and the measured head box around it, in source pixels."""

    fx: float
    fy: float
    fw: float
    fh: float
    top: float
    measured: bool
    subject: bool = True

    @property
    def left(self) -> float:
        return self.fx - 0.12 * self.fw

    @property
    def right(self) -> float:
        return self.fx + self.fw * 1.12

    @property
    def chin(self) -> float:
        return self.fy + self.fh

    def as_list(self) -> list[float]:
        return [round(self.fx, 1), round(self.fy, 1), round(self.fw, 1), round(self.fh, 1), round(self.top, 1), int(self.measured), int(self.subject)]

    @classmethod
    def from_list(cls, row) -> "Head":
        subject = bool(row[6]) if len(row) > 6 else True
        return cls(float(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), bool(row[5]), subject)


def main_faces(boxes: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    """Faces at least a tenth the area of the largest. Background specks are ignored."""
    if not boxes:
        return []
    largest = max(w * h for _x, _y, w, h in boxes)
    return [b for b in boxes if b[2] * b[3] >= MAIN_FACE_SHARE * largest and b[2] >= 16 and b[3] >= 16]


def head_top_from_mask(mask: np.ndarray | None, face: tuple[float, float, float, float]) -> tuple[float, bool]:
    """Top row of the person directly above this face. Returns (y, measured)."""
    x, y, w, h = face
    geometric = y - MIN_HEAD_ABOVE_FACE * h
    if mask is None:
        return y - FALLBACK_HEAD_ABOVE_FACE * h, False
    height, width = mask.shape[:2]
    x0 = int(max(0, x + 0.15 * w))
    x1 = int(min(width, x + 0.85 * w))
    if x1 <= x0:
        return y - FALLBACK_HEAD_ABOVE_FACE * h, False
    band = mask[:, x0:x1] > 127
    row_share = band.mean(axis=1)
    start = int(min(height - 1, max(0, y + 0.2 * h)))
    cap = y - 1.0 * h
    limit = int(max(0, cap))
    top = start
    gap = 0
    allowed_gap = max(2, int(0.06 * h))
    for row in range(start, limit - 1, -1):
        if row_share[row] >= 0.10:
            top = row
            gap = 0
        else:
            gap += 1
            if gap > allowed_gap:
                break
    if top >= start:
        return y - FALLBACK_HEAD_ABOVE_FACE * h, False
    if cap > 0 and top <= limit + 1:
        # The mask runs on into décor or another person above: the crown is not separable here.
        return y - FALLBACK_HEAD_ABOVE_FACE * h, False
    return float(min(top, geometric)), True


def measure_heads(mask: np.ndarray | None, boxes: list[tuple[float, float, float, float]]) -> list[Head]:
    """Subjects are faces at least 30% the area of the largest. Smaller faces are guests in the background:
    they may sit outside the window, but a window may never slice through one."""
    heads = []
    faces = main_faces(boxes)
    largest = max((w * h for _x, _y, w, h in faces), default=0)
    for face in faces:
        top, measured = head_top_from_mask(mask, face)
        heads.append(Head(face[0], face[1], face[2], face[3], top, measured, face[2] * face[3] >= SUBJECT_FACE_SHARE * largest))
    return heads


def sharp_box(gray: np.ndarray) -> list[float]:
    """The part of the file that is real picture, not blurred copies of its own edges."""
    import cv2

    height, width = gray.shape[:2]
    scale = 512.0 / width
    small = cv2.resize(gray, (512, max(8, int(height * scale))))
    lap = np.abs(cv2.Laplacian(small.astype(np.float32), cv2.CV_32F))
    kernel = np.ones(7) / 7

    def edges(profile):
        n = len(profile)
        med = float(np.median(profile[n // 4 : 3 * n // 4])) or 1.0
        lo, hi = 0, n - 1
        while lo < n // 3 and profile[lo] < 0.22 * med:
            lo += 1
        while hi > 2 * n // 3 and profile[hi] < 0.22 * med:
            hi -= 1
        if lo < 0.03 * n:
            lo = 0
        if hi > 0.97 * n:
            hi = n - 1
        return lo, hi

    left, right = edges(np.convolve(lap.mean(axis=0), kernel, "same"))
    top, bottom = edges(np.convolve(lap.mean(axis=1), kernel, "same"))
    return [round(left / scale, 1), round(top / scale, 1), round((right - left + 1) / scale, 1), round((bottom - top + 1) / scale, 1)]


def classify_subjects(heads: list[Head], width: int, height: int, bounds=None) -> list[Head]:
    """A guest already cut by the file's edge is background: a window must leave them out entirely.
    The largest faces stay subjects, so a main person cut by the file still fails the photograph."""
    bx, by, bw, bh = bounds or (0, 0, width, height)
    largest = max((h.fw * h.fh for h in heads), default=0)
    out = []
    for h in heads:
        cut = h.left < bx or h.right > bx + bw or h.top <= by + 1 or h.chin > by + bh
        background = h.fw * h.fh < SUBJECT_FACE_SHARE * largest or (cut and h.fw * h.fh < 0.7 * largest)
        out.append(Head(h.fx, h.fy, h.fw, h.fh, h.top, h.measured, not background))
    return out


def source_problems(heads: list[Head], width: int, height: int, bounds: list[float] | None = None) -> list[str]:
    """Defects the file already has. No crop can fix them."""
    if bounds is not None:
        bx, by, bw, bh = bounds
        heads = [Head(h.fx - bx, h.fy - by, h.fw, h.fh, h.top - by, h.measured, h.subject) for h in heads]
        width, height = int(bw), int(bh)
    heads = [h for h in heads if h.subject]
    problems = []
    for head in heads:
        if head.top <= 1.0 or head.top - 0.0 < HEADROOM_FACE * head.fh * 0.5:
            problems.append("source_cuts_head")
            break
    for head in heads:
        if head.chin + CHIN_FACE * head.fh > height + 1:
            problems.append("source_cuts_chin")
            break
    for head in heads:
        if head.left < 0 or head.right > width:
            problems.append("source_cuts_side")
            break
    return problems


def window_report(crop: tuple[float, float, float, float], heads: list[Head]) -> dict:
    """Measure one placed window. Every number is in face heights so sizes compare."""
    cx, cy, cw, ch = crop
    worst_headroom = None
    problems: list[str] = []
    for head in heads:
        if not head.subject:
            outside = head.right <= cx or head.left >= cx + cw or head.chin <= cy or head.top >= cy + ch
            if STRICT_PEOPLE:
                # A guest whose head shows at all is in the picture: the whole head and both
                # shoulders must be in. A guest is left out only when the shoulders are out too.
                side = side_margin() * head.fw
                outside = (
                    head.fx + head.fw + side <= cx or head.fx - side >= cx + cw
                    or head.chin <= cy or head.top >= cy + ch
                )
                inside = (
                    head.fx - side >= cx and head.fx + head.fw + side <= cx + cw
                    and head.top >= cy and head.chin <= cy + ch
                )
            else:
                outside = head.fx + head.fw <= cx or head.fx >= cx + cw or head.chin <= cy or head.fy >= cy + ch
                inside = head.fx >= cx and head.fx + head.fw <= cx + cw and head.top >= cy and head.chin <= cy + ch
            if not inside and not outside:
                problems.append("background_face_cut")
            continue
        room = (head.top - cy) / head.fh
        worst_headroom = room if worst_headroom is None else min(worst_headroom, room)
        inside_x = head.fx >= cx and head.fx + head.fw <= cx + cw
        if not inside_x or head.fy < cy or head.chin > cy + ch:
            problems.append("face_cut")
            continue
        if head.top < cy:
            problems.append("hair_cut")
        elif room < HEADROOM_FACE:
            problems.append("headroom_low")
        if (cy + ch) - head.chin < CHIN_FACE * head.fh:
            problems.append("chin_tight")
        side = (max(SIDE_FACE, SHOULDER_FACE) if STRICT_PEOPLE else SIDE_FACE) * head.fw
        if head.left < cx or head.right > cx + cw:
            problems.append("side_cut")
        elif (head.fx - cx) < side or (cx + cw) - (head.fx + head.fw) < side:
            problems.append("shoulder_cut" if STRICT_PEOPLE else "side_tight")
    if STRICT_PEOPLE:
        shown = [h for h in heads if h.subject and h.fx >= cx and h.fx + h.fw <= cx + cw]
        if len(shown) > people_cap(cw / max(1.0, ch)):
            problems.append("too_many_people")
    return {"headroom_face": None if worst_headroom is None else round(worst_headroom, 3), "problems": sorted(set(problems))}


def people_cap(aspect: float) -> int:
    """How many people a window of this shape may be asked to hold whole."""
    if aspect >= 1.0:
        return 10**6
    return max(2, int(aspect * PEOPLE_PER_ASPECT))


def side_margin() -> float:
    return max(SIDE_FACE, SHOULDER_FACE) if STRICT_PEOPLE else SIDE_FACE


def head_safe_crop(
    width: int,
    height: int,
    heads: list[Head],
    aspect: float,
    zoom: float = 1.0,
    bounds: tuple[float, float, float, float] | None = None,
    allow_subset: bool = False,
) -> tuple[int, int, int, int] | None:
    """Largest window of the slot aspect that keeps every head whole, placed from the head box.

    zoom < 1 asks for a tighter window (0.6 = 60% of the largest window). The
    window never gets tighter than the people need. None means this photograph
    cannot fill this slot shape without a cut, so the caller picks another photo
    or flags the slot for manual review.
    """
    if bounds is not None:
        bx, by, bw, bh = bounds
        shifted = [Head(h.fx - bx, h.fy - by, h.fw, h.fh, h.top - by, h.measured, h.subject) for h in heads]
        inner = head_safe_crop(int(bw), int(bh), shifted, aspect, zoom, None, allow_subset)
        if inner is None:
            return None
        return int(inner[0] + bx), int(inner[1] + by), inner[2], inner[3]
    if width <= 0 or height <= 0 or aspect <= 0:
        return None
    if width / height > aspect:
        full_h = float(height)
        full_w = full_h * aspect
    else:
        full_w = float(width)
        full_h = full_w / aspect
    everyone = heads
    heads = [h for h in heads if h.subject]
    if not heads:
        cw, ch = full_w * zoom, full_h * zoom
        return int((width - cw) / 2), int((height - ch) / 2), int(cw), int(ch)
    top_need = min(h.top - HEADROOM_FACE * h.fh * 1.6 for h in heads)
    bottom_need = max(h.chin + CHIN_FACE * h.fh * 1.6 for h in heads)
    pad = side_margin() * (1.25 if STRICT_PEOPLE else 1.6)
    left_need = min(h.fx - pad * h.fw for h in heads)
    right_need = max(h.fx + h.fw + pad * h.fw for h in heads)
    need_w = right_need - left_need
    need_h = bottom_need - top_need
    min_scale = max(need_w / full_w, need_h / full_h)
    if min_scale > 1.0:
        return _subset_crop(width, height, everyone, aspect, zoom) if allow_subset else None
    scale = max(min_scale, min(1.0, zoom))
    cw, ch = full_w * scale, full_h * scale
    centre_x = (left_need + right_need) / 2
    cx = min(max(0.0, centre_x - cw / 2), width - cw)
    # Put the head top a little below the top edge: a photographer's headroom, not centre crop.
    head_top = min(h.top for h in heads)
    cy = head_top - max(HEADROOM_FACE * 1.6 * max(h.fh for h in heads), 0.07 * ch)
    cy = min(max(0.0, cy), height - ch)
    crop = (int(round(cx)), int(round(cy)), int(round(cw)), int(round(ch)))
    if min_scale > 1.0 or window_report(crop, everyone)["problems"]:
        # Widen to the whole frame once: a guest sliced at the edge is often solved by more room.
        if scale < 1.0:
            wide = head_safe_crop(width, height, everyone, aspect, 1.0)
            if wide is not None and wide != crop:
                return wide
        return _subset_crop(width, height, everyone, aspect, zoom) if allow_subset else None
    return crop


def _subset_crop(width, height, everyone, aspect, zoom):
    """A tighter frame on some of a group, for a small slot.

    The main (largest) face always stays in. Everyone left out must be wholly out:
    no part of their head band, side margin included, may enter the window.
    """
    subjects = sorted((h for h in everyone if h.subject), key=lambda h: h.fx)
    if len(subjects) < 2:
        return None
    main = max(subjects, key=lambda h: h.fw * h.fh)
    k = subjects.index(main)
    n = len(subjects)
    for size in range(n - 1, 0, -1):
        for start in range(max(0, k - size + 1), min(k, n - size) + 1):
            keep = subjects[start:start + size]
            drop = [h for h in subjects if h not in keep]
            trial = [Head(h.fx, h.fy, h.fw, h.fh, h.top, h.measured, h in keep) for h in everyone]
            crop = head_safe_crop(width, height, trial, aspect, zoom)
            if crop is None:
                continue
            x0, x1 = crop[0], crop[0] + crop[2]
            m = side_margin()
            clear = all(
                h.fx + h.fw * (1 + m) <= x0 or h.fx - h.fw * m >= x1
                for h in drop
            )
            if clear and not window_report(crop, trial)["problems"]:
                return crop
    return None


def crop_problems(crop, heads: list[Head], allow_subset: bool = False) -> list[str]:
    """Problems with a placed window. With allow_subset, people wholly left out of a
    tight frame are fine, but the main face must be in and nobody may be sliced."""
    if not heads:
        return []
    if allow_subset:
        x0, x1 = crop[0], crop[0] + crop[2]
        subjects = [h for h in heads if h.subject]
        if subjects:
            main = max(subjects, key=lambda h: h.fw * h.fh)
            outside = {
                id(h)
                for h in subjects
                if h is not main and (h.fx + h.fw * (1 + side_margin()) <= x0 or h.fx - h.fw * side_margin() >= x1)
            }
            heads = [Head(h.fx, h.fy, h.fw, h.fh, h.top, h.measured, h.subject and id(h) not in outside) for h in heads]
    return list(window_report(crop, heads)["problems"])
