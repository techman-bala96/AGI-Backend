"""Reject a person photograph that does not contain a whole head, and check the window it is placed in.

A body with no detected face is not a portrait. A face whose hair is already cut off
in the file cannot be repaired by the slot. A placed window must keep every face
inside it, with eight percent of the window above the hair.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.placement import primary_faces
from app.subject_detect import detect_faces_pil

HEADROOM = 0.08
HAIR_ABOVE_FACE = 0.35
MIN_SLOT_WIDTH = 0.28
MIN_SLOT_ASPECT = 0.45
MIN_PAGE_COVER = 0.42
MIN_BLUR = 25.0
MIN_LUMA = 55.0
PERSON_CATEGORIES = {"bride", "groom", "mother", "father", "honoree", "solo", "couple", "family", "group"}


def _luma(image: Image.Image) -> float:
    small = image.convert("L").resize((48, 48))
    return float(np.asarray(small).mean())


def _blur(image: Image.Image) -> float:
    gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _hair_top(face) -> float:
    return face.y - min(HAIR_ABOVE_FACE * face.h, face.y)


def _padded_sides(image: Image.Image) -> bool:
    """A sharp picture sitting inside blurred copies of its own edges."""
    gray = np.asarray(image.convert("L"))
    _height, width = gray.shape
    band = max(8, width // 10)

    def detail(sl):
        return float(cv2.Laplacian(sl, cv2.CV_64F).var())

    left_out, left_in = detail(gray[:, :band]), detail(gray[:, band : 2 * band])
    right_out, right_in = detail(gray[:, -band:]), detail(gray[:, -2 * band : -band])
    return left_out < 2 and right_out < 2 and left_in > 150 and right_in > 150


def _dark_empty_half(image: Image.Image) -> bool:
    gray = np.asarray(image.convert("L"))
    _height, width = gray.shape
    left = float(gray[:, : int(width * 0.4)].mean())
    right = float(gray[:, int(width * 0.6) :].mean())
    return (right < 48 and left > right + 22) or (left < 48 and right > left + 22)


def source_problems(image: Image.Image, faces, category: str, hard: bool) -> list[str]:
    problems = []
    if hard:
        problems.append("marked_unusable")
    mains = primary_faces(list(faces))
    person = category in PERSON_CATEGORIES or bool(mains)
    if person and _blur(image) < MIN_BLUR:
        problems.append("blurry")
    if person and _luma(image) < MIN_LUMA:
        problems.append("too_dark")
    if category in PERSON_CATEGORIES and not mains:
        problems.append("headless_body")
        return problems
    if _padded_sides(image):
        problems.append("source_cuts_hair")
    if _dark_empty_half(image):
        problems.append("empty_half")
    for face in primary_faces(list(faces)):
        if face.y < max(2.0, 0.18 * face.h):
            problems.append("source_cuts_hair")
            break
        if face.y2 > image.height - 2:
            problems.append("source_cuts_chin")
            break
    return problems


def face_safe_crop(image: Image.Image, faces, aspect: float) -> tuple[int, int, int, int] | None:
    """A window of the requested aspect that keeps every main face, with headroom.

    aspect is slot width divided by slot height. None means this photograph cannot
    fill that slot without cutting a head or leaving the hair against the edge.
    """
    width, height = image.size
    mains = primary_faces(list(faces))
    if not mains:
        if width / height > aspect:
            crop_h = height
            crop_w = max(1, int(round(height * aspect)))
            crop_x = max(0, (width - crop_w) // 2)
            crop_y = 0
        else:
            crop_w = width
            crop_h = max(1, int(round(width / aspect)))
            crop_x = 0
            crop_y = max(0, (height - crop_h) // 2)
        crop_w = min(crop_w, width - crop_x)
        crop_h = min(crop_h, height - crop_y)
        return crop_x, crop_y, crop_w, crop_h
    left = max(0.0, min(face.x - 0.5 * face.w for face in mains))
    right = min(float(width), max(face.x2 + 0.5 * face.w for face in mains))
    hair = min(_hair_top(face) for face in mains)
    chin = min(float(height), max(face.y2 + 1.05 * face.h for face in mains))
    subject_h = max(8.0, chin - hair)
    subject_w = max(8.0, right - left)
    crop_h = subject_h / 0.78
    crop_w = crop_h * aspect
    if crop_w < subject_w:
        crop_w = subject_w
        crop_h = crop_w / aspect
    crop_h = min(crop_h, float(height))
    crop_w = min(crop_w, float(width))
    crop_y = hair - HEADROOM * crop_h
    crop_x = (left + right) / 2 - crop_w / 2
    crop_x = min(max(0.0, crop_x), width - crop_w)
    crop_y = min(max(0.0, crop_y), height - crop_h)
    for face in mains:
        if face.x < crop_x - 1 or face.y < crop_y - 1 or face.x2 > crop_x + crop_w + 1 or face.y2 > crop_y + crop_h + 1:
            return None
    return int(crop_x), int(crop_y), max(1, int(crop_w)), max(1, int(crop_h))


def top_pad(image: Image.Image, faces, crop: tuple[int, int, int, int] | None) -> float:
    """Extra fraction of the slot to leave above the photograph so the hair is not on the edge."""
    if crop is None:
        return 0.0
    mains = primary_faces(list(faces))
    if not mains:
        return 0.0
    _x, y, _w, h = crop
    hair = min(_hair_top(face) for face in mains)
    room = (hair - y) / max(1, h)
    if room >= HEADROOM:
        return 0.0
    return float(min(0.18, HEADROOM - max(0.0, room)))


def window_problems(image: Image.Image, faces, crop: tuple[int, int, int, int] | None) -> list[str]:
    if crop is None:
        return ["head_not_in_window"]
    x, y, w, h = crop
    problems = []
    mains = primary_faces(list(faces))
    for face in mains:
        if face.y2 > y + h + 1 or face.x < x - 1 or face.x2 > x + w + 1 or face.y < y - 1:
            problems.append("head_cut")
            break
    if mains:
        top = image.crop((x, y, x + w, y + max(1, int(h * 0.22))))
        arr = np.asarray(top.convert("RGB")).astype(float)
        bright = arr.mean() > 175 and (arr.max(axis=2) - arr.min(axis=2)).mean() < 18
        face_in_top = any(_hair_top(face) < y + 0.35 * h for face in mains)
        if bright and not face_in_top:
            problems.append("sky_only")
    return problems


def slot_is_narrow(slot_w: int, slot_h: int, spread_w: int, spread_h: int) -> bool:
    short = min(spread_w, spread_h)
    if slot_w < MIN_SLOT_WIDTH * short and slot_h < MIN_SLOT_WIDTH * short:
        return True
    if slot_h > 0 and slot_w / slot_h < MIN_SLOT_ASPECT and slot_w < 0.34 * spread_w:
        return True
    return False


def page_coverage(spread, placed: list) -> tuple[float, float]:
    """Fraction of each page covered by a filled slot. A slot that crosses the fold counts on both."""
    width, height = spread.width, spread.height
    landscape = width >= height
    left = right = 0
    page = (width * height) / 2
    for slot, photo in zip(spread.slots, placed):
        if photo is None:
            continue
        area = slot.w * slot.h
        if landscape:
            mid = width / 2
            on_left = slot.x < mid
            on_right = slot.x + slot.w > mid
        else:
            mid = height / 2
            on_left = slot.y < mid
            on_right = slot.y + slot.h > mid
        if on_left and on_right:
            left += area / 2
            right += area / 2
        elif on_left:
            left += area
        else:
            right += area
    return left / page, right / page


@lru_cache(maxsize=512)
def _cached_faces(path: str, width: int, height: int):
    with Image.open(path) as image:
        image = image.convert("RGB")
        return tuple(detect_faces_pil(image))
