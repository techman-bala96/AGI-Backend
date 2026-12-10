"""Face- and body-safe photo placement for the real PSD sheets.

Every frame is filled edge to edge with a cover crop of the frame's exact shape.
The crop keeps every main face and the whole head (hair included) inside the
visible outline of the frame, leaves natural headroom, and never puts the frame
edge on a joint (neck, elbows/waist, wrists/hips, knees, ankles). Tall frames
prefer the full person. A photo whose people cannot be kept whole is not used
for that frame; another photo is chosen instead.

Photos are matched to frames on one sheet with a global assignment: the largest
(hero) frame gets the strongest couple/portrait photo, tall frames get single
people or couples, wide frames get groups and wide shots, long strips get
details, venue or wide group shots. A photo is used once per sheet.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

Box = tuple[float, float, float, float]  # x, y, w, h in pixels

# Body proportions, in head heights measured down from the top of the head.
JOINTS = (1.45, 3.0, 4.0, 6.0, 7.5)  # neck, elbows/waist, wrists/hips, knees, ankles
JOINT_GAP = 0.3
MIN_HEADROOM = 0.035  # of the crop height, above the highest head
MAIN_FACE = 0.45  # a face at least this fraction of the largest face is a main subject
SHOULDER = 0.45  # side room past the head box, in face widths


@dataclass
class Photo:
    id: str
    width: int
    height: int
    faces: list[Box] = field(default_factory=list)
    people: list[Box] = field(default_factory=list)
    name: str = ""
    quality: float = 0.5


@dataclass
class Frame:
    id: str
    aspect: float  # width / height of the frame on paper
    area: float  # share of the sheet, 0..1
    mask: list[list[float]] | None = None  # visible outline, frame-normalised


@dataclass
class Fit:
    crop: Box
    score: float
    full_body: bool = False


# ---------------------------------------------------------------- geometry

def _inside_poly(u: float, v: float, poly: list[list[float]]) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > v) != (yj > v) and u < (xj - xi) * (v - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def head_box(face: Box) -> Box:
    """Face box grown to the whole head: hair on top, ears at the sides, chin below."""
    x, y, w, h = face
    return (x - 0.24 * w, y - 0.6 * h, w * 1.48, h * 1.85)


def _unit(face: Box) -> tuple[float, float]:
    """Top of head and head height for a face box."""
    x, y, w, h = face
    return y - 0.6 * h, 1.45 * h


def _person_for(face: Box, people: list[Box]) -> Box | None:
    fx, fy, fw, fh = face
    cx, cy = fx + fw / 2, fy + fh / 2
    best = None
    for p in people:
        px, py, pw, ph = p
        if px <= cx <= px + pw and py - fh <= cy <= py + ph * 0.45:
            if best is None or pw * ph < best[2] * best[3]:
                best = p
    return best


def _split_faces(faces: list[Box]) -> tuple[list[Box], list[Box]]:
    if not faces:
        return [], []
    top = max(f[3] for f in faces)
    main = [f for f in faces if f[3] >= MAIN_FACE * top]
    minor = [f for f in faces if f[3] < MAIN_FACE * top]
    return main, minor


def _box_in_crop(b: Box, crop: Box) -> bool:
    x, y, w, h = b
    cx, cy, cw, ch = crop
    return x >= cx - 0.5 and y >= cy - 0.5 and x + w <= cx + cw + 0.5 and y + h <= cy + ch + 0.5


def _box_out_crop(b: Box, crop: Box) -> bool:
    x, y, w, h = b
    cx, cy, cw, ch = crop
    return x + w <= cx or x >= cx + cw or y + h <= cy or y >= cy + ch


def _box_in_mask(b: Box, crop: Box, mask: list[list[float]] | None) -> bool:
    if not mask:
        return True
    x, y, w, h = b
    cx, cy, cw, ch = crop
    pts = [(x, y), (x + w, y), (x, y + h), (x + w, y + h), (x + w / 2, y), (x + w / 2, y + h), (x, y + h / 2), (x + w, y + h / 2)]
    for px, py in pts:
        u = (px - cx) / cw
        v = (py - cy) / ch
        if not _inside_poly(min(max(u, 0.001), 0.999), min(max(v, 0.001), 0.999), mask):
            return False
    return True


def _cut_ok(bottom: float, photo: Photo, face: Box) -> tuple[bool, bool]:
    """Is the crop bottom a good place to cut this person? Returns (ok, whole person)."""
    if bottom >= photo.height - 1:
        return True, False  # the photo itself ends here; the crop adds no cut
    top, unit = _unit(face)
    person = _person_for(face, photo.people)
    feet = person[1] + person[3] if person else top + 8 * unit
    feet = min(feet, float(photo.height))
    if bottom >= feet - 0.15 * unit:
        return True, feet < photo.height - 2
    k = (bottom - top) / unit
    if k < 1.95:
        return False, False  # would show only a head and neck
    for joint in JOINTS:
        if abs(k - joint) < JOINT_GAP:
            return False, False
    return True, False


# ---------------------------------------------------------------- crops

def best_crop(photo: Photo, frame: Frame) -> Fit | None:
    """Best cover crop of exactly the frame's shape, or None when people would be cut."""
    W, H = float(photo.width), float(photo.height)
    aspect = frame.aspect
    if W < 2 or H < 2 or aspect <= 0:
        return None
    if W / H > aspect:
        ch0, cw0 = H, H * aspect
    else:
        cw0, ch0 = W, W / aspect
    main, minor = _split_faces(photo.faces)
    heads = [head_box(f) for f in main]
    for hb in heads:  # a face already cut by the photo edge can never be whole
        if hb[0] < -0.02 * W or hb[0] + hb[2] > W * 1.02 or hb[1] + hb[3] > H * 1.02:
            return None
    tall = aspect < 0.9
    best: Fit | None = None
    if heads:
        gx0 = min(h[0] for h in heads)
        gx1 = max(h[0] + h[2] for h in heads)
        gy0 = min(h[1] for h in heads)
    scales = [1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.64, 0.58, 0.52, 0.46, 0.4]
    for s in scales:
        cw, ch = cw0 * s, ch0 * s
        if heads and (gx1 - gx0) > cw:
            continue
        xs = {0.0, W - cw}
        ys = {0.0, H - ch}
        for k in range(1, 8):
            xs.add((W - cw) * k / 8)
            ys.add((H - ch) * k / 8)
        if heads:
            mid = (gx0 + gx1) / 2
            xs.add(min(max(0.0, mid - cw / 2), W - cw))
            for room in (0.06, 0.1, 0.15):
                ys.add(min(max(0.0, gy0 - room * ch), H - ch))
        for x in xs:
            for y in ys:
                crop = (x, y, cw, ch)
                fit = _judge(photo, frame, crop, main, minor, heads, tall, s)
                if fit and (best is None or fit.score > best.score):
                    best = fit
    return best


def _judge(photo, frame, crop, main, minor, heads, tall, scale) -> Fit | None:
    x, y, cw, ch = crop
    for f in minor:  # background faces: whole or not at all
        hb = head_box(f)
        if not (_box_in_crop(hb, crop) or _box_out_crop(hb, crop)):
            return None
        if _box_in_crop(hb, crop) and not _box_in_mask(hb, crop, frame.mask):
            return None
    for p in photo.people:
        if p[3] < 0.35 * ch or any(_person_for(f, [p]) for f in photo.faces):
            continue
        hb = (p[0] + 0.28 * p[2], p[1], 0.44 * p[2], 0.14 * p[3])  # head of a person seen without a face
        if not (_box_in_crop(hb, crop) or _box_out_crop(hb, crop)):
            return None
    whole = True
    for f, hb in zip(main, heads):
        if not _box_in_crop(hb, crop):
            return None
        if not _box_in_mask(hb, crop, frame.mask):
            return None
        if hb[1] - y < MIN_HEADROOM * ch and y > 0.5:
            return None
        side = SHOULDER * f[2]  # keep the shoulders, not just the ears
        if (hb[0] - side < x and x > 0.5) or (hb[0] + hb[2] + side > x + cw and x + cw < photo.width - 0.5):
            return None
        ok, full = _cut_ok(y + ch, photo, f)
        if not ok:
            return None
        whole = whole and full
    score = 40.0 * scale  # keep as much of the photograph as possible
    if heads:
        top = min(h[1] for h in heads)
        room = (top - y) / ch
        score -= 60 * max(0.0, 0.05 - room) + 40 * max(0.0, room - 0.22)
        mid = (min(h[0] for h in heads) + max(h[0] + h[2] for h in heads)) / 2
        score -= 25 * abs(mid - (x + cw / 2)) / cw
        if tall and whole:
            score += 25
        size = max(f[3] for f in main) / ch
        score -= 30 * max(0.0, 0.05 - size)  # people too small to read
    return Fit(crop=crop, score=score, full_body=bool(heads) and whole)


# ---------------------------------------------------------------- matching

def frame_kind(frame: Frame) -> str:
    if frame.aspect >= 3.0:
        return "strip"
    if frame.aspect < 0.9:
        return "tall"
    if frame.aspect >= 1.3:
        return "wide"
    return "square"


def suit(photo: Photo, frame: Frame, fit: Fit, hero: bool) -> float:
    main, _ = _split_faces(photo.faces)
    n = len(main)
    kind = frame_kind(frame)
    ratio = photo.width / max(1, photo.height)
    keep = min(ratio, frame.aspect) / max(ratio, frame.aspect)  # share of the photo the frame shows
    score = fit.score + 35 * keep + 10 * photo.quality
    if hero:
        score += {0: -80, 1: 18, 2: 45, 3: 28}.get(n, 15)
        score += 15 * keep
    elif kind == "tall":
        score += {0: -25, 1: 22, 2: 16}.get(n, -10)
        if fit.full_body:
            score += 12
    elif kind == "strip":
        score += 22 if n == 0 else (6 if n >= 3 else -4)
    elif kind == "wide":
        score += {0: 0, 1: 2, 2: 12}.get(n, 18)
    else:
        score += {0: 4, 1: 12, 2: 10}.get(n, 2)
    if frame.area < 0.05 and n >= 4:
        score -= 15
    return score


def assign(frames: list[Frame], photos: list[Photo], used: set[str] | None = None) -> dict[str, tuple[Photo, Fit]]:
    """Global best assignment, one photo per frame, never a photo twice."""
    from .fill_assign import hungarian_min

    used = used or set()
    pool = [p for p in photos if p.id not in used]
    if not frames or not pool:
        return {}
    hero_id = max(frames, key=lambda f: f.area).id
    big = 1e6
    cost = []
    fits: dict[tuple[int, int], Fit] = {}
    for i, frame in enumerate(frames):
        row = []
        for j, photo in enumerate(pool):
            fit = best_crop(photo, frame)
            if fit is None:
                row.append(big)
                continue
            fits[(i, j)] = fit
            row.append(-suit(photo, frame, fit, frame.id == hero_id) * (1 + 2 * frame.area))
        cost.append(row)
    # Square the matrix with neutral rows ourselves; very large padding loses precision.
    width = max(len(frames), len(pool))
    square = [row + [big] * (width - len(row)) for row in cost] + [[0.0] * width for _ in range(width - len(frames))]
    out = {}
    for i, j in hungarian_min(square):
        if i >= len(frames) or j >= len(pool) or cost[i][j] >= big / 2:
            continue
        out[frames[i].id] = (pool[j], fits[(i, j)])
    return out


# ---------------------------------------------------------------- detection

_HERE = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def _yolo():
    paths = [os.environ.get("YOLO_PERSON_WEIGHTS", ""), str(_HERE.parent / "yolov8x.pt"), str(_HERE.parent / "yolov8n.pt")]
    for path in paths:
        if path and os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
            try:
                from ultralytics import YOLO

                return YOLO(path)
            except Exception:
                return None
    return None


def detect(image_bgr) -> dict:
    """Faces (YuNet) and people (YOLO when its weights are present), in pixels of this image."""
    import cv2

    from .face_detect import face_boxes

    h, w = image_bgr.shape[:2]
    scale = min(1.0, 1600.0 / max(w, h))
    small = cv2.resize(image_bgr, (int(w * scale), int(h * scale))) if scale < 1 else image_bgr
    faces = [(x / scale, y / scale, bw / scale, bh / scale) for x, y, bw, bh in face_boxes(small)]
    faces = [f for f in faces if f[3] >= 0.012 * h]
    people: list[Box] = []
    model = _yolo()
    if model is not None:
        try:
            res = model.predict(small, classes=[0], conf=0.35, verbose=False, imgsz=960)[0]
            for x0, y0, x1, y1 in res.boxes.xyxy.tolist():
                people.append((x0 / scale, y0 / scale, (x1 - x0) / scale, (y1 - y0) / scale))
        except Exception:
            people = []
    if model is not None:
        # YuNet sometimes sees faces in statues, lamps and flowers: keep faces that belong to a person.
        def owned(f: Box) -> bool:
            cx, cy = f[0] + f[2] / 2, f[1] + f[3] / 2
            return any(p[0] - 0.1 * p[2] <= cx <= p[0] + 1.1 * p[2] and p[1] - f[3] <= cy <= p[1] + 0.6 * p[3] for p in people)

        faces = [f for f in faces if owned(f)]
    return {"faces": [list(map(lambda v: round(v, 1), f)) for f in faces],
            "people": [list(map(lambda v: round(v, 1), p)) for p in people],
            "detector": "yunet+yolo" if model is not None else "yunet"}


def crop_region(photo: Photo, crop: Box) -> list[float]:
    x, y, w, h = crop
    return [round(x / photo.width, 5), round(y / photo.height, 5), round(w / photo.width, 5), round(h / photo.height, 5)]


def is_real_psd_sheet(layout: dict | None) -> bool:
    return bool(isinstance(layout, dict) and layout.get("design_url"))


def frames_for(slots, canvas_w: float = 8400.0, canvas_h: float = 4500.0) -> list[Frame]:
    out = []
    for slot in slots:
        w = float(slot.width_pct or 0) / 100.0
        h = float(slot.height_pct or 0) / 100.0
        if w <= 0 or h <= 0:
            continue
        mask = (slot.instructions or {}).get("mask") if isinstance(slot.instructions, dict) else None
        points = mask.get("points") if isinstance(mask, dict) and mask.get("kind") != "rect" else None
        out.append(Frame(id=str(slot.id), aspect=(w * canvas_w) / (h * canvas_h), area=w * h, mask=points))
    return out
