"""Face-safe photo fit used by previews, auto-fill, and the template editor.

A crop is valid only when every face that belongs to the slot's main people
sits fully inside it, with headroom, and the crop does not slice a head, chin,
hand line, or the rest of the visible body. Background faces never move the
crop. If the slot shape cannot do that, the photo is not placed there.
"""
from __future__ import annotations

from dataclasses import dataclass


HEADROOM = 0.30
MIN_HEADROOM = 0.14
# YuNet's box starts at the forehead. Hair sits above that box.
# A source with less than SOURCE_MIN_HAIR of the face height above the box
# has already cut the hair. The crop keeps up to HAIR_HEADROOM of that
# height, and never asks for hair the file does not contain.
SOURCE_MIN_HAIR = 0.18
HAIR_HEADROOM = 0.38
SIDE_PAD = 0.42
BUST_BELOW = 1.15
FULL_BODY_BELOW = 2.6


@dataclass(frozen=True)
class FaceBox:
    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def area(self) -> float:
        return self.w * self.h


@dataclass(frozen=True)
class Crop:
    x: int
    y: int
    w: int
    h: int

    def contains(self, box: FaceBox, pad: float = 0) -> bool:
        return (
            box.x - pad >= self.x - 0.5
            and box.y - pad >= self.y - 0.5
            and box.x2 + pad <= self.x + self.w + 0.5
            and box.y2 + pad <= self.y + self.h + 0.5
        )

    def intersects(self, box: FaceBox) -> bool:
        return not (
            box.x2 < self.x + 0.5
            or box.x > self.x + self.w - 0.5
            or box.y2 < self.y + 0.5
            or box.y > self.y + self.h - 0.5
        )


def primary_faces(faces: list[FaceBox]) -> list[FaceBox]:
    """Largest faces are the people the slot is about. Tiny background faces are not."""
    if not faces:
        return []
    largest = max(face.area for face in faces)
    # Edge people in a group are smaller than the nearest face. They still
    # have to stay whole. Only specks well under a tenth of the main face
    # are treated as background.
    kept = [face for face in faces if face.area >= 0.10 * largest and face.w >= 18 and face.h >= 18]
    return kept or list(faces)


def hair_crown_y(face: FaceBox) -> float | None:
    """Y of the top of the hair. None when the file itself cuts the hair off."""
    if face.h < 8 or face.y < SOURCE_MIN_HAIR * face.h:
        return None
    return face.y - min(HAIR_HEADROOM * face.h, face.y * 0.85)


def _person_box(face: FaceBox, img_w: int, img_h: int) -> tuple[float, float, float, float] | None:
    """Visible person around one face. None when the source already cuts the head or a side."""
    if face.w < 8 or face.h < 8:
        return None
    if face.x < 2 or face.y < 2 or face.x2 > img_w - 2 or face.y2 > img_h - 2:
        return None
    crown = hair_crown_y(face)
    if crown is None:
        return None
    head = face.y - crown
    side_need = max(0.55 * face.w, 24)
    if face.x < side_need or img_w - face.x2 < side_need:
        return None
    side = min(max(SIDE_PAD, 0.7) * face.w, face.x - 2, img_w - face.x2 - 2)
    below = img_h - face.y2
    if below > FULL_BODY_BELOW * face.h:
        bottom = float(img_h - 1)
    else:
        bottom = min(float(img_h - 1), face.y2 + min(below, BUST_BELOW * face.h))
    return face.x - side, face.y - head, face.x2 + side, bottom


def _subject_box(
    faces: list[FaceBox], img_w: int, img_h: int
) -> tuple[float, float, float, float] | None:
    left, top, right, bottom = img_w, img_h, 0.0, 0.0
    for face in faces:
        box = _person_box(face, img_w, img_h)
        if box is None:
            return None
        left = min(left, box[0])
        top = min(top, box[1])
        right = max(right, box[2])
        bottom = max(bottom, box[3])
    if right - left < 8 or bottom - top < 8:
        return None
    return left, top, right, bottom


def orientation_compatible(image_w: int, image_h: int, slot_w: int, slot_h: int) -> bool:
    """Portrait photographs go to portrait slots, landscape to landscape."""
    if image_w <= 0 or image_h <= 0 or slot_w <= 0 or slot_h <= 0:
        return False
    image_ratio = image_w / image_h
    slot_ratio = slot_w / slot_h
    if slot_ratio >= 1.35 and image_ratio < 0.92:
        return False
    if slot_ratio <= 0.72 and image_ratio > 1.15:
        return False
    return True


def people_count_ok(face_count: int, min_people: int, max_people: int) -> bool:
    if min_people <= 0 and max_people <= 0:
        return face_count == 0
    upper = max_people if max_people > 0 else min_people
    lower = max(min_people, 0)
    return lower <= face_count <= upper


def role_match(
    photo_roles: set[str],
    slot_roles: list[str],
    face_count: int,
    min_people: int,
    max_people: int,
    *,
    principals: set[str] | None = None,
) -> bool:
    """The photograph shows the slot's main people, and the head count agrees."""
    if not slot_roles:
        return face_count == 0 and people_count_ok(face_count, min_people, max(max_people, 0))
    if not people_count_ok(face_count, min_people, max_people):
        return False
    needed = set(slot_roles)
    if principals is not None:
        main = needed & principals
        if main:
            return main <= photo_roles
        return bool(needed & photo_roles)
    return needed <= photo_roles


def _balanced(crop: Crop, left: float, top: float, right: float, bottom: float, faces: list[FaceBox]) -> bool:
    if crop.w < 2 or crop.h < 2:
        return False
    pad_left = left - crop.x
    pad_right = crop.x + crop.w - right
    if pad_left < -1 or pad_right < -1:
        return False
    if abs(pad_left - pad_right) > 0.18 * crop.w:
        return False
    highest = min(face.y for face in faces)
    if highest - crop.y < 0.025 * crop.h:
        return False
    if bottom > crop.y + crop.h + 1:
        return False
    return True


def _partial_background(crop: Crop, faces: list[FaceBox], mains: list[FaceBox]) -> bool:
    main_ids = {(round(face.x, 1), round(face.y, 1), round(face.w, 1)) for face in mains}
    for face in faces:
        key = (round(face.x, 1), round(face.y, 1), round(face.w, 1))
        if key in main_ids:
            continue
        if crop.intersects(face) and not crop.contains(face):
            return True
    return False


def fit_crop(
    image_w: int,
    image_h: int,
    faces: list[FaceBox],
    slot_w: int,
    slot_h: int,
) -> Crop | None:
    """Slot-shaped crop that keeps every main face and the visible body. None if it would cut someone."""
    if image_w < 2 or image_h < 2 or slot_w < 1 or slot_h < 1:
        return None
    if not orientation_compatible(image_w, image_h, slot_w, slot_h):
        return None
    aspect = slot_w / slot_h
    mains = primary_faces(faces)
    if not faces:
        return _fit_empty(image_w, image_h, aspect)
    if not mains:
        return None
    subject = _subject_box(mains, image_w, image_h)
    if subject is None:
        return None
    left, top, right, bottom = subject
    sub_w = right - left
    sub_h = bottom - top
    if sub_w / sub_h > aspect:
        crop_w = sub_w
        crop_h = sub_w / aspect
    else:
        crop_h = sub_h
        crop_w = sub_h * aspect
    if crop_w > image_w + 0.5 or crop_h > image_h + 0.5:
        return None
    cx = (left + right) / 2
    cy = (top + bottom) / 2
    x = cx - crop_w / 2
    y = cy - crop_h / 2
    if x < 0:
        x = 0.0
    if y < 0:
        y = 0.0
    if x + crop_w > image_w:
        x = image_w - crop_w
    if y + crop_h > image_h:
        y = image_h - crop_h
    crop = Crop(
        max(0, int(round(x))),
        max(0, int(round(y))),
        max(1, int(round(crop_w))),
        max(1, int(round(crop_h))),
    )
    crop = Crop(
        crop.x,
        crop.y,
        min(image_w - crop.x, crop.w),
        min(image_h - crop.y, crop.h),
    )
    for face in mains:
        if not crop.contains(face):
            return None
        if face.y - MIN_HEADROOM * face.h < crop.y - 0.5:
            return None
    if not _balanced(crop, left, top, right, bottom, mains):
        return None
    if _partial_background(crop, faces, mains):
        return None
    if abs((crop.w / crop.h) - aspect) > 0.04:
        return None
    return _lift_for_hair(crop, mains, image_h)


def _lift_for_hair(crop: Crop, faces: list[FaceBox], image_h: int) -> Crop | None:
    """Move the crop up so a little of the frame sits above the hair, when the file has those pixels."""
    crowns = [hair_crown_y(face) for face in faces]
    if any(crown is None for crown in crowns):
        return None
    need = 0.02 * crop.h
    top = min(crown for crown in crowns if crown is not None)
    if top - crop.y >= need:
        return crop
    y = top - need
    if y < 0 or y + crop.h > image_h + 0.5:
        return None
    lifted = Crop(crop.x, max(0, int(round(y))), crop.w, crop.h)
    if lifted.y + lifted.h > image_h:
        return None
    return lifted


def _fit_empty(image_w: int, image_h: int, aspect: float) -> Crop | None:
    """Detail stills have no face. Match the slot shape from the centre of the frame."""
    if image_w / image_h > aspect:
        crop_h = float(image_h)
        crop_w = crop_h * aspect
        if crop_w > image_w:
            return None
        x = (image_w - crop_w) / 2
        return Crop(int(round(x)), 0, int(round(crop_w)), image_h)
    crop_w = float(image_w)
    crop_h = crop_w / aspect
    if crop_h > image_h:
        return None
    y = (image_h - crop_h) / 2
    return Crop(0, int(round(y)), image_w, int(round(crop_h)))


def normalized_crop(crop: Crop, image_w: int, image_h: int) -> list[float]:
    return [
        crop.x / image_w,
        crop.y / image_h,
        crop.w / image_w,
        crop.h / image_h,
    ]


def fold_hits_faces(crop: Crop, faces: list[FaceBox], fold_ratio: float, margin: float = 0.045) -> bool:
    """True when a face sits on the spread fold. The fold is one continuous crop."""
    if crop.w < 2:
        return True
    x0 = crop.x + (fold_ratio - margin) * crop.w
    x1 = crop.x + (fold_ratio + margin) * crop.w
    for face in faces:
        if face.x2 < x0 or face.x > x1:
            continue
        return True
    return False


def crop_clips_faces(crop: Crop, faces: list[FaceBox]) -> bool:
    """True when a stored crop slices any detected face or its crown."""
    for face in faces:
        if not crop.contains(face):
            return True
        if face.y - MIN_HEADROOM * face.h < crop.y - 0.5:
            return True
    return False


def visual_dhash_bytes(gray_row: bytes, width: int, height: int) -> int:
    """Difference hash from an 9×8 grayscale buffer packed row-major."""
    if width != 9 or height != 8 or len(gray_row) < 72:
        raise ValueError("dhash expects 9x8 gray pixels")
    bits = 0
    for y in range(8):
        row = gray_row[y * 9 : (y + 1) * 9]
        for x in range(8):
            bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
    return bits


def visually_same(left: int, right: int, *, threshold: int = 8) -> bool:
    return (left ^ right).bit_count() <= threshold


# Faces a mask can hold without pushing someone into the cut-away.
SHAPE_MAX_FACES = {
    "circle": 1,
    "diamond": 1,
    "oval": 1,
    "capsule": 1,
    "arch": 2,
    "hexagon": 4,
    "rounded": 8,
    "rect": 30,
}

_HEXAGON = (
    (0.50, 0.03),
    (0.96, 0.27),
    (0.96, 0.73),
    (0.50, 0.97),
    (0.04, 0.73),
    (0.04, 0.27),
)


def _capsule_rx(aspect: float) -> float:
    """Horizontal radius of a circular end, in slot-local units. aspect is width/height."""
    return min(0.46, 0.47 / max(aspect, 0.35))


def mask_path(shape: str, *, aspect: float = 1.6) -> list[list[float]]:
    """Slot-local polygon, each point in 0..1. The visible photo is inside this path."""
    if shape == "capsule":
        import math

        rx = _capsule_rx(aspect)
        ry = 0.47
        left = [
            [rx + rx * math.cos(math.pi / 2 + math.pi * i / 16), 0.5 + ry * math.sin(math.pi / 2 + math.pi * i / 16)]
            for i in range(17)
        ]
        right = [
            [1 - rx + rx * math.cos(-math.pi / 2 + math.pi * i / 16), 0.5 + ry * math.sin(-math.pi / 2 + math.pi * i / 16)]
            for i in range(17)
        ]
        return left + right
    if shape == "rect":
        return [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    if shape in {"circle", "oval"}:
        import math

        rx = 0.48 if shape == "circle" else 0.47
        ry = 0.48 if shape == "circle" else 0.46
        return [
            [0.5 + rx * math.cos(2 * math.pi * i / 48), 0.5 + ry * math.sin(2 * math.pi * i / 48)]
            for i in range(48)
        ]
    if shape == "diamond":
        return [[0.5, 0.02], [0.98, 0.5], [0.5, 0.98], [0.02, 0.5]]
    if shape == "arch":
        import math

        crown = [
            [0.5 + 0.46 * math.cos(math.pi * (1 - i / 24)), 0.42 - 0.40 * math.sin(math.pi * (1 - i / 24))]
            for i in range(25)
        ]
        return crown + [[0.96, 0.98], [0.04, 0.98]]
    if shape == "hexagon":
        return [list(point) for point in _HEXAGON]
    if shape == "rounded":
        import math

        radius = 0.16
        points: list[list[float]] = []
        corners = ((1 - radius, radius, 1.5), (1 - radius, 1 - radius, 0.0), (radius, 1 - radius, 0.5), (radius, radius, 1.0))
        # quarter circles: top-right, bottom-right, bottom-left, top-left
        starts = (1.5, 0.0, 0.5, 1.0)
        centers = ((1 - radius, radius), (1 - radius, 1 - radius), (radius, 1 - radius), (radius, radius))
        for (cx, cy), start in zip(centers, starts):
            for step in range(9):
                angle = math.pi * (start + step / 8 * 0.5)
                points.append([cx + radius * math.cos(angle), cy + radius * math.sin(angle)])
        return points
    return [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]


def _in_polygon(x: float, y: float, polygon: tuple[tuple[float, float], ...]) -> bool:
    inside = False
    j = len(polygon) - 1
    for i, (xi, yi) in enumerate(polygon):
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def mask_contains(shape: str, x: float, y: float, *, aspect: float = 1.6) -> bool:
    """True when a slot-local point is inside the visible mask, with a small inset."""
    if shape == "capsule":
        rx = _capsule_rx(aspect)
        ry = 0.46
        if rx <= x <= 1 - rx:
            return 0.04 <= y <= 0.96
        cx = rx if x < rx else 1 - rx
        return ((x - cx) / rx) ** 2 + ((y - 0.5) / ry) ** 2 <= 1
    if x < 0.012 or y < 0.012 or x > 0.988 or y > 0.988:
        return False
    if shape == "rect":
        return True
    if shape == "rounded":
        radius = 0.16
        if radius <= x <= 1 - radius or radius <= y <= 1 - radius:
            return True
        for cx, cy in ((radius, radius), (1 - radius, radius), (radius, 1 - radius), (1 - radius, 1 - radius)):
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2:
                return True
        return False
    if shape == "circle":
        return ((x - 0.5) / 0.47) ** 2 + ((y - 0.5) / 0.47) ** 2 <= 1
    if shape == "oval":
        return ((x - 0.5) / 0.46) ** 2 + ((y - 0.5) / 0.45) ** 2 <= 1
    if shape == "diamond":
        return abs(x - 0.5) / 0.46 + abs(y - 0.5) / 0.46 <= 1
    if shape == "arch":
        if y >= 0.42:
            return 0.05 <= x <= 0.95
        return (x - 0.5) ** 2 + (y - 0.42) ** 2 <= 0.45 ** 2
    if shape == "hexagon":
        return _in_polygon(x, y, _HEXAGON)
    return True


def _critical_points(faces: list[FaceBox], image_w: int, image_h: int) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for face in faces:
        crown = hair_crown_y(face)
        if crown is None:
            continue
        side = min(0.22 * face.w, face.x - 1, image_w - face.x2 - 1)
        side = max(0.0, side)
        below = min(0.35 * face.h, max(0.0, image_h - face.y2 - 2))
        cx = face.x + face.w / 2
        ear_y = face.y + 0.25 * face.h
        shoulder_y = min(image_h - 2, face.y2 + below)
        points.extend(
            (
                (face.x, face.y),
                (face.x2, face.y),
                (face.x, face.y2),
                (face.x2, face.y2),
                (cx, crown),
                (face.x - side, ear_y),
                (face.x2 + side, ear_y),
                (cx, face.y2 + below),
                (face.x, shoulder_y),
                (face.x2, shoulder_y),
            )
        )
    return points


def _in_cutout(sx: float, sy: float, cutouts: list[tuple[float, float, float, float]] | None) -> bool:
    """True when a slot-local point falls in a hole cut by another slot, or on its edge."""
    if not cutouts:
        return False
    for x, y, w, h in cutouts:
        if x - 0.02 <= sx <= x + w + 0.02 and y - 0.02 <= sy <= y + h + 0.02:
            return True
    return False


def _points_in_mask(
    crop: Crop,
    points: list[tuple[float, float]],
    shape: str,
    *,
    aspect: float = 1.6,
    cutouts: list[tuple[float, float, float, float]] | None = None,
) -> bool:
    if crop.w < 2 or crop.h < 2:
        return False
    xs: list[float] = []
    ys: list[float] = []
    for px, py in points:
        sx = (px - crop.x) / crop.w
        sy = (py - crop.y) / crop.h
        if not mask_contains(shape, sx, sy, aspect=aspect) or _in_cutout(sx, sy, cutouts):
            return False
        xs.append(sx)
        ys.append(sy)
    if shape not in {"rect", "capsule"} and xs:
        if abs((min(xs) + max(xs)) / 2 - 0.5) > 0.12:
            return False
    return True


def _clear_fold(
    crop: Crop,
    faces: list[FaceBox],
    fold_ratio: float,
    image_w: int,
    points: list[tuple[float, float]],
    shape: str,
    aspect: float,
    cutouts: list[tuple[float, float, float, float]] | None,
) -> Crop | None:
    """Slide the crop sideways until no face sits on the fold seam."""
    mains = primary_faces(faces)
    for step in (0.0, -0.08, 0.08, -0.16, 0.16, -0.24, 0.24, -0.32, 0.32):
        x = int(round(crop.x + step * crop.w))
        x = min(max(0, x), max(0, image_w - crop.w))
        trial = Crop(x, crop.y, min(crop.w, image_w - x), crop.h)
        if fold_hits_faces(trial, mains, fold_ratio):
            continue
        if mains and not all(trial.contains(face) for face in mains):
            continue
        if points and not _points_in_mask(trial, points, shape, aspect=aspect, cutouts=cutouts):
            continue
        return trial
    return None


def fit_in_mask(
    image_w: int,
    image_h: int,
    faces: list[FaceBox],
    slot_w: int,
    slot_h: int,
    shape: str = "rect",
    *,
    fold_ratio: float | None = None,
    cutouts: list[tuple[float, float, float, float]] | None = None,
) -> Crop | None:
    """Crop whose visible mask keeps every face, crown, and upper body inside the shape."""
    if len(primary_faces(faces)) > SHAPE_MAX_FACES.get(shape, 30):
        return None
    base = fit_crop(image_w, image_h, faces, slot_w, slot_h)
    if base is None:
        return None
    aspect = slot_w / max(1, slot_h)
    mains = primary_faces(faces)
    points = _critical_points(mains, image_w, image_h) if mains else []
    if shape == "rect" and not cutouts:
        crop = base
    elif not mains:
        crop = base
    else:
        crop = base if _points_in_mask(base, points, shape, aspect=aspect, cutouts=cutouts) else None
        if crop is None:
            left = min(px for px, _py in points)
            right = max(px for px, _py in points)
            top = min(py for _px, py in points)
            bottom = max(py for _px, py in points)
            cx = (left + right) / 2
            cy = (top + bottom) / 2
            sub_w = max(8.0, right - left)
            sub_h = max(8.0, bottom - top)
            for scale in (1.15, 1.35, 1.6, 1.9, 2.2, 2.6):
                if sub_w / sub_h > aspect:
                    crop_w = sub_w * scale
                    crop_h = crop_w / aspect
                else:
                    crop_h = sub_h * scale
                    crop_w = crop_h * aspect
                if crop_w > image_w or crop_h > image_h:
                    continue
                x = min(max(0.0, cx - crop_w / 2), image_w - crop_w)
                y = min(max(0.0, cy - crop_h / 2), image_h - crop_h)
                trial = Crop(int(round(x)), int(round(y)), int(round(crop_w)), int(round(crop_h)))
                trial = Crop(trial.x, trial.y, min(image_w - trial.x, trial.w), min(image_h - trial.y, trial.h))
                if _points_in_mask(trial, points, shape, aspect=aspect, cutouts=cutouts) and all(
                    trial.contains(face) for face in mains
                ):
                    crop = trial
                    break
        if crop is None:
            return None
    if fold_ratio is not None:
        return _clear_fold(crop, faces, fold_ratio, image_w, points, shape, aspect, cutouts)
    return crop
