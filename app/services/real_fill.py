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

import numpy as np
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
    detail: dict | None = None  # row profile of detail and plainness, for strips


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
    penalty: float = 0.0  # > 0: the best this photo can do is cut a head or an object; used only when nothing whole fits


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
    if frame.aspect >= STRIP_ASPECT:
        return strip_crop(photo, frame)
    building = _building_box(photo.detail or {})
    if building and not (photo.faces and max(f[3] for f in photo.faces) >= 0.12 * photo.height):
        return _building_crop(photo, frame, building)
    return _best_crop_plain(photo, frame)


def _building_crop(photo: Photo, frame: Frame, box: list[float]) -> Fit | None:
    """A building photo goes into a frame only when the whole building (roofline, both ends) fits."""
    W, H = float(photo.width), float(photo.height)
    aspect = frame.aspect
    cw, ch = (W, W / aspect) if W / H <= aspect else (H * aspect, H)
    m = 0.02
    x0, y0, x1, y1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    if y1 - y0 + 2 * m * ch > ch or x1 - x0 + 2 * m * cw > cw:
        return None
    ys = min(max(0.0, (y0 + y1) / 2 - ch / 2), H - ch)
    xs = min(max(0.0, (x0 + x1) / 2 - cw / 2), W - cw)
    if y0 - m * ch < ys or y1 + m * ch > ys + ch or x0 - m * cw < xs or x1 + m * cw > xs + cw:
        return None
    return Fit(crop=(xs, ys, cw, ch), score=50.0, full_body=False)


def _best_crop_plain(photo: Photo, frame: Frame) -> Fit | None:
    W, H = float(photo.width), float(photo.height)
    if not photo.faces and frame.aspect > W / H + 1e-6 and frame.aspect >= WIDE_OBJECT_ASPECT:
        obj = (photo.detail or {}).get("object")
        if obj and obj[2] < COMPACT_MAX_WIDTH:
            # Plates, lamps and jewellery sets are often a group of pieces that one box misses
            # (toe rings beside a jasmine bunch cut by the photo edge), so a wide frame gets a
            # scene or people instead.
            return None
        if _scene_cut_at_top(photo):
            return None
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
            row.append((-suit(photo, frame, fit, frame.id == hero_id) + fit.penalty) * (1 + 2 * frame.area))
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
    return {"detail": detail_profile(image_bgr),
            "faces": [list(map(lambda v: round(v, 1), f)) for f in faces],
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


# ---------------------------------------------------------------- strips and pills

STRIP_ASPECT = 3.0  # frames at least this wide are strips (the pill rows of sheet 4 are 4.2..6.2)
PROFILE_BINS = 64
STRIP_MIN_DETAIL = 85.0  # mean gradient in the band; plain cloth, sky, stone and wood are lower
STRIP_MAX_PLAIN = 0.72
STRIP_HEADROOM = 0.08  # of the band height, above every head
STRIP_HEADROOM_AT_PHOTO_EDGE = 0.3  # of the face height, when the band starts at the photo top
COMPACT_MAX_WIDTH = 0.66  # a foreground box narrower than this is a compact object, not a scene
STRIP_OBJECT_MARGIN = 0.04  # of the band height, around a compact object
STRIP_SKY_MARGIN = 0.04  # a scene band may start this far above the sky line
STRIP_MAX_SKY = 0.45  # share of the band that may be sky
STRIP_SCENE_MIN_SKY = 0.10  # sky line below this: the photo top is not open sky
STRIP_SCENE_MAX_TOP = 0.45  # top-edge content above this with no sky: the subject is cut at the photo top


def detail_profile(image_bgr) -> dict:
    """Row profile of detail (gradient energy) and colour, in PROFILE_BINS horizontal bands.

    Used for strips: a band is good when it holds detail (temple, house, flowers, faces) and is
    not plain cloth, sky or stone, and when the detail does not run on past the band's top and
    bottom edges (which would mean the subject is cut there)."""
    import cv2

    h, w = image_bgr.shape[:2]
    scale = min(1.0, 480.0 / w)
    small = cv2.resize(image_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else image_bgr
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    grad = np.sqrt(cv2.Sobel(g, cv2.CV_32F, 1, 0) ** 2 + cv2.Sobel(g, cv2.CV_32F, 0, 1) ** 2)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    bins = ((hsv[..., 0] // 9) * 4 + (hsv[..., 1] // 64)).astype(np.int32)
    sh = small.shape[0]
    detail, plain = [], []
    for k in range(PROFILE_BINS):
        a, b = int(k * sh / PROFILE_BINS), max(int(k * sh / PROFILE_BINS) + 1, int((k + 1) * sh / PROFILE_BINS))
        detail.append(float(grad[a:b].mean()))
        hist = np.bincount(bins[a:b].ravel(), minlength=72) / max(1, bins[a:b].size)
        plain.append(float(hist.max()))
    return {
        "detail": [round(v, 1) for v in detail],
        "plain": [round(v, 3) for v in plain],
        "object": object_box(image_bgr),
        "sky": sky_line(image_bgr),
        "top": top_edge_content(image_bgr),
        "struct": structure_extent(image_bgr),
        "v": DETAIL_VERSION,
    }


DETAIL_VERSION = 4  # 2: compact-object box and sky line; 4: building extent under open sky


def object_box(image_bgr) -> list[float] | None:
    """Box of a compact foreground object (brass plate, kalasam, lamp, jewellery) or None for scenes.

    GrabCut with the top, left and right borders as background. A mandap, venue or flower scene has
    no compact foreground and returns None."""
    import cv2

    h, w = image_bgr.shape[:2]
    sw = 320
    small = cv2.resize(image_bgr, (sw, max(1, int(sw * h / w))), interpolation=cv2.INTER_AREA)
    sh = small.shape[0]
    mask = np.full((sh, sw), cv2.GC_PR_BGD, np.uint8)
    bw = int(0.06 * sw)
    bh = int(0.06 * sh)
    mask[:bh, :] = cv2.GC_BGD
    mask[:, :bw] = cv2.GC_BGD
    mask[:, -bw:] = cv2.GC_BGD
    mask[int(0.25 * sh):int(0.8 * sh), int(0.25 * sw):int(0.75 * sw)] = cv2.GC_PR_FGD
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(small, mask, None, bgd, fgd, 3, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    fg = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    ncc, lab, stats, _ = cv2.connectedComponentsWithStats(fg)
    if ncc < 2:
        return None
    big = 1 + int(np.argmax(stats[1:, 4]))
    x, y, bw2, bh2, _a = stats[big]
    return [round(float(x / sw), 4), round(float(y / sh), 4), round(float(bw2 / sw), 4), round(float(bh2 / sh), 4)]


def structure_extent(image_bgr) -> list[float] | None:
    """[x0, top, x1] of a structure standing under open sky (a house, hall or roof), or None.

    Columns whose first non-sky row is below the photo top have sky above them; their span is the
    structure's width and the smallest such row is its highest point (the ridge)."""
    import cv2

    h, w = image_bgr.shape[:2]
    sw = 480
    small = cv2.resize(image_bgr, (sw, max(1, int(sw * h / w))), interpolation=cv2.INTER_AREA)
    sh = small.shape[0]
    hsv = cv2.cvtColor(cv2.GaussianBlur(small, (0, 0), 2), cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0].astype(np.int32), hsv[..., 1].astype(np.int32), hsv[..., 2].astype(np.int32)
    sky = ((hue >= 85) & (hue <= 135) & (sat > 20) & (val > 100)).astype(np.uint8)
    ff = sky.copy()
    flood = np.zeros((sh + 2, sw + 2), np.uint8)
    for x in range(sw):
        if ff[0, x] == 1:
            cv2.floodFill(ff, flood, (x, 0), 2)
    sk = ff == 2
    if sk[:3].mean() < 0.25:
        return None  # no open sky along the top: a close-up or an interior
    tops = np.array([(np.where(~sk[:, c])[0][0] if (~sk[:, c]).any() else sh) for c in range(sw)], dtype=np.float32)
    win = 15
    sm = np.array([np.median(tops[max(0, c - win):c + win + 1]) for c in range(sw)])
    cols = np.where(sm > 0.03 * sh)[0]
    if len(cols) < 0.1 * sw:
        return None
    return [round(float(cols[0] / sw), 4), round(float(sm[cols].min() / sh), 4), round(float(cols[-1] / sw), 4)]


def top_edge_content(image_bgr) -> float:
    """Share of the top 5% of the photo that is neither the top-border colour nor sky.

    High when flowers, leaves or a roof run into the top edge of the photo (the subject is already
    cut by the photo), low when the top is open sky above a mandap or building."""
    import cv2

    h, w = image_bgr.shape[:2]
    sw = 480
    small = cv2.resize(image_bgr, (sw, max(1, int(sw * h / w))), interpolation=cv2.INTER_AREA)
    sh = small.shape[0]
    lab = cv2.cvtColor(cv2.GaussianBlur(small, (0, 0), 2), cv2.COLOR_BGR2LAB).astype(np.float32)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    band = max(2, int(0.05 * sh))
    ref = np.median(lab[: max(1, int(0.01 * sh))].reshape(-1, 3), axis=0)
    dist = np.sqrt(((lab[:band] - ref) ** 2).sum(axis=2))
    hue, sat, val = hsv[:band, ..., 0].astype(np.int32), hsv[:band, ..., 1].astype(np.int32), hsv[:band, ..., 2].astype(np.int32)
    sky = (hue >= 90) & (hue <= 130) & (sat > 25) & (val > 110)
    return round(float(((dist > 20) & (~sky)).mean()), 4)


def sky_line(image_bgr, pct: float = 60.0) -> float:
    """Where the sky ends: for each column, the first row that is not sky connected to the top
    border; returns the pct-th percentile of those rows (0..1). 0 when there is no sky."""
    import cv2

    h, w = image_bgr.shape[:2]
    sw = 480
    small = cv2.resize(image_bgr, (sw, max(1, int(sw * h / w))), interpolation=cv2.INTER_AREA)
    sh = small.shape[0]
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0].astype(np.int32), hsv[..., 1].astype(np.int32), hsv[..., 2].astype(np.int32)
    sky = ((hue >= 90) & (hue <= 130) & (sat > 25) & (val > 110)).astype(np.uint8)
    ff = sky.copy()
    flood = np.zeros((sh + 2, sw + 2), np.uint8)
    for x in range(sw):
        if ff[0, x] == 1:
            cv2.floodFill(ff, flood, (x, 0), 2)
    skyc = ff == 2
    tops = []
    for c in range(sw):
        idx = np.where(~skyc[:, c])[0]
        tops.append(idx[0] / sh if len(idx) else 1.0)
    return round(float(np.percentile(np.array(tops), pct)), 4)


def _profile_mean(values: list[float], v0: float, v1: float) -> float:
    n = len(values)
    a = min(n - 1, max(0, int(v0 * n)))
    b = min(n, max(a + 1, int(np.ceil(v1 * n))))
    return float(np.mean(values[a:b]))


def _visible_u_range(mask: list[list[float]] | None, v: float = 0.5) -> tuple[float, float]:
    """Horizontal span of the visible outline at height v (slot-normalised)."""
    if not mask:
        return 0.0, 1.0
    xs = []
    j = len(mask) - 1
    for i in range(len(mask)):
        (x1, y1), (x2, y2) = mask[i], mask[j]
        if (y1 > v) != (y2 > v):
            xs.append(x1 + (v - y1) * (x2 - x1) / ((y2 - y1) or 1e-9))
        j = i
    if len(xs) < 2:
        return 0.0, 1.0
    return max(0.0, min(xs)), min(1.0, max(xs))


WIDE_OBJECT_ASPECT = 2.2  # wide frames: a compact object must be whole inside the visible outline


def _scene_cut_at_top(photo: Photo) -> bool:
    """A scene whose subject runs into the top edge of the photo: no open sky above it."""
    prof = photo.detail or {}
    sky = float(prof.get("sky") or 0.0)
    top = float(prof.get("top") or 0.0)
    return sky < STRIP_SCENE_MIN_SKY and top > STRIP_SCENE_MAX_TOP


def _safe_u(mask: list[list[float]] | None, va: float, vb: float) -> tuple[float, float]:
    """Inscribed safe span: the horizontal range visible on every row between va and vb (slot-normalised).
    The rounded pill ends make this narrower than the bounding box."""
    if not mask:
        return 0.0, 1.0
    lo, hi = 0.0, 1.0
    va, vb = max(0.0, min(va, vb)), min(1.0, max(va, vb))
    n = 12
    for k in range(n + 1):
        a, b = _visible_u_range(mask, min(0.999, max(0.001, va + (vb - va) * k / n)))
        lo, hi = max(lo, a), min(hi, b)
    return lo, hi


def _building_box(prof: dict) -> list[float] | None:
    """[x0, y0, x1, y1] of a building (object box joined with the structure under open sky), photo-normalised."""
    obj, st = prof.get("object"), prof.get("struct")
    if not obj or not st or obj[2] < 0.4:
        return None
    return [min(st[0], obj[0]), min(st[1], obj[1]), max(st[2], obj[0] + obj[2]), obj[1] + obj[3]]


def _head_cut(hb: Box, y: float, ch: float) -> float:
    """Share of the head box that falls outside the band (top or bottom)."""
    top_cut = max(0.0, (y + 0.02 * ch) - hb[1])
    bot_cut = max(0.0, (hb[1] + hb[3]) - (y + ch))
    return (top_cut + bot_cut) / max(hb[3], 1e-6)


def strip_crop(photo: Photo, frame: Frame) -> Fit | None:
    """Cover crop for a strip/pill. Whole subject first; otherwise the least-bad crop with a penalty,
    so that no slot is ever left empty."""
    fit = _strip_crop(photo, frame, relaxed=False)
    return fit if fit is not None else _strip_crop(photo, frame, relaxed=True)


def _strip_crop(photo: Photo, frame: Frame, relaxed: bool) -> Fit | None:
    W, H = float(photo.width), float(photo.height)
    if W / H > frame.aspect:
        return None  # photo wider than the strip: the sides would be cropped, not handled here
    cw, ch = W, W / frame.aspect
    if ch > H:
        return None
    prof = photo.detail or {}
    detail, plain = prof.get("detail"), prof.get("plain")
    building = _building_box(prof)
    faces = photo.faces
    if prof.get("struct") and not building and len(faces) <= 1:
        faces = []  # a mandap or hall under open sky: one "face" is a statue or decoration, judge it as a scene
    if building and faces and max(f[3] for f in faces) >= 0.12 * H:
        building = None  # real people in the photo: judge by the heads, not by the building behind them
    people = bool(faces) and building is None
    best: Fit | None = None
    steps = 48
    for k in range(steps + 1):
        y = (H - ch) * k / steps
        v0, v1 = y / H, (y + ch) / H
        band = v1 - v0
        score, cut = 0.0, 0.0
        if people:
            main, minor = _split_faces(faces)
            if not main:
                continue
            ok = True
            for f in main + minor:
                hb = head_box(f)
                c = _head_cut(hb, y, ch)
                if hb[1] < y + STRIP_HEADROOM * ch or hb[1] + hb[3] > y + ch - 0.04 * ch:
                    ok = False
                if not _box_in_mask(hb, (0.0, y, cw, ch), frame.mask):
                    ok = False
                    c += 0.5
                cut += c
            if not ok and not relaxed:
                continue
            top = min(head_box(f)[1] for f in main)
            bot = max(head_box(f)[1] + head_box(f)[3] for f in main)
            score = 60 - 80 * abs(((top + bot) / 2 - y) / ch - 0.47)
            left = min(head_box(f)[0] for f in main)
            right = max(head_box(f)[0] + head_box(f)[2] for f in main)
            ulo, uhi = _visible_u_range(frame.mask, 0.5)
            score -= 40 * abs(((left + right) / 2 / cw) - (ulo + uhi) / 2)
            if len(main) >= 2:
                score += 6  # side-by-side couples and groups suit a wide band
        else:
            inside = _profile_mean(detail, v0, v1) if detail else 100.0
            if not relaxed:
                if not detail or inside < STRIP_MIN_DETAIL or _profile_mean(plain, v0, v1) > STRIP_MAX_PLAIN:
                    continue
            elif inside < STRIP_MIN_DETAIL:
                cut += 0.3  # filler-like band: only when nothing else is left
            obj = prof.get("object")
            sky = float(prof.get("sky") or 0.0)
            if building:
                bx0, by0, bx1, by1 = building
                m = STRIP_OBJECT_MARGIN * band
                top_cut = max(0.0, v0 - (by0 - m))
                bot_cut = max(0.0, (by1 + m) - v1)
                lo, hi = _safe_u(frame.mask, (by0 - v0) / band, (by1 - v0) / band)
                side_cut = max(0.0, lo - bx0) + max(0.0, bx1 - hi)
                c = (top_cut + bot_cut) / max(by1 - by0, 1e-6) + side_cut
                if c > 1e-6 and not relaxed:
                    continue
                cut += c
                score = 40 - 40 * abs(v0 - (by0 - m)) / max(band, 1e-6)
            elif obj and obj[2] < COMPACT_MAX_WIDTH:
                o_top, o_bot = obj[1], obj[1] + obj[3]
                m = STRIP_OBJECT_MARGIN * band
                lo, hi = _safe_u(frame.mask, (o_top - v0) / band, (o_bot - v0) / band)
                side_cut = max(0.0, lo - obj[0]) + max(0.0, obj[0] + obj[2] - hi)
                c = (max(0.0, v0 - (o_top - m)) + max(0.0, (o_bot + m) - v1)) / max(o_bot - o_top, 1e-6) + side_cut
                if c > 1e-6 and not relaxed:
                    continue
                cut += c
                centre = ((o_top + o_bot) / 2 - v0) / band
                score = 60 - 80 * abs(centre - 0.5)
            else:
                if _scene_cut_at_top(photo):
                    if not relaxed:
                        return None
                    cut += 0.4
                want = max(0.0, sky - STRIP_SKY_MARGIN)
                top_sky = max(0.0, min(v1, sky) - v0) / band
                if not relaxed:
                    if v0 > want + 0.015 or top_sky > STRIP_MAX_SKY:
                        continue
                else:
                    cut += 0.5 * max(0.0, top_sky - STRIP_MAX_SKY) + 2.0 * max(0.0, v0 - want - 0.015)
                score = 50 + inside / 10 - 40 * abs(v0 - want) / max(band, 1e-6) - 30 * top_sky
        penalty = 0.0 if cut <= 1e-6 else 60.0 + 400.0 * cut
        if not relaxed and penalty:
            continue
        fit = Fit(crop=(0.0, y, cw, ch), score=score - penalty * 0.0, full_body=False, penalty=penalty)
        key = fit.score - penalty
        if best is None or key > best.score - best.penalty:
            best = fit
    return best
