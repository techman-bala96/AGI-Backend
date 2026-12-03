"""Slot masks: rectangles, ellipses, polygons, and PSD layer masks.

Stage 1 of a match uses this geometry. A face that sits inside the bounding
box but outside the visible mask is a failed fit.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable


Point = tuple[float, float]


def rect_mask() -> dict:
    return {"kind": "rect", "points": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]}


def ellipse_mask(steps: int = 48) -> dict:
    points = []
    for i in range(steps):
        t = 2 * math.pi * i / steps
        points.append([0.5 + 0.5 * math.cos(t), 0.5 + 0.5 * math.sin(t)])
    return {"kind": "ellipse", "points": points}


def circle_mask(aspect: float = 1.0, steps: int = 48) -> dict:
    """Circle inscribed in the slot. aspect is slot width / slot height, so a wide box stays a circle."""
    aspect = aspect if aspect > 0 else 1.0
    if aspect >= 1:
        rx, ry = 0.5 / aspect, 0.5
    else:
        rx, ry = 0.5, 0.5 * aspect
    points = []
    for i in range(steps):
        t = 2 * math.pi * i / steps
        points.append([0.5 + rx * math.cos(t), 0.5 + ry * math.sin(t)])
    return {"kind": "circle", "points": points}


def diamond_mask() -> dict:
    return {"kind": "diamond", "points": [[0.5, 0.0], [1.0, 0.5], [0.5, 1.0], [0.0, 0.5]]}


def arch_mask(steps: int = 24) -> dict:
    """Round top, flat bottom. Points are slot-normalised."""
    points = [[0.0, 1.0], [0.0, 0.45]]
    for i in range(steps + 1):
        t = math.pi * (1 - i / steps)
        points.append([0.5 + 0.5 * math.cos(t), 0.45 - 0.45 * math.sin(t)])
    points.append([1.0, 0.45])
    points.append([1.0, 1.0])
    return {"kind": "arch", "points": points}


def point_in_polygon(x: float, y: float, points: Iterable[Point], margin: float = 0.0) -> bool:
    """Even-odd test. margin shrinks the polygon toward its centroid."""
    poly = list(points)
    if len(poly) < 3:
        return False
    if margin:
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        poly = [(cx + (px - cx) * (1 - margin), cy + (py - cy) * (1 - margin)) for px, py in poly]
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def body_points(face: tuple[float, float, float, float], width: int, height: int) -> list[Point]:
    """Head, shoulders and hands in image pixels. Hands are omitted when the photo does not reach them."""
    x, y, w, h = face
    cx = x + w / 2
    points = [
        (cx, y - 0.4 * h),
        (cx, y + h),
        (x, y + 0.3 * h),
        (x + w, y + 0.3 * h),
        (cx - 0.9 * w, y + h + 0.35 * h),
        (cx + 0.9 * w, y + h + 0.35 * h),
        (cx - 1.05 * w, y + h + 1.15 * h),
        (cx + 1.05 * w, y + h + 1.15 * h),
    ]
    kept = []
    for px, py in points:
        if 0 <= px <= width and 0 <= py <= height:
            kept.append((px, py))
    return kept


def crop_to_slot(px: float, py: float, crop: tuple[float, float, float, float]) -> Point:
    x, y, w, h = crop
    return ((px - x) / w, (py - y) / h)


def people_inside_mask(
    faces: list[tuple[float, float, float, float]],
    width: int,
    height: int,
    crop: tuple[float, float, float, float],
    mask_points: list[list[float]],
    *,
    headroom: float = 0.04,
) -> str | None:
    """None when every visible head, shoulder and hand lies inside the mask."""
    poly = [(p[0], p[1]) for p in mask_points]
    if len(poly) < 3:
        return "slot has no mask"
    for face in faces:
        for px, py in body_points(face, width, height):
            u, v = crop_to_slot(px, py, crop)
            if u < -0.02 or v < -0.02 or u > 1.02 or v > 1.02:
                return "the crop cuts a head, hand or shoulder"
            if not point_in_polygon(u, v, poly, margin=headroom):
                return "a head or hand falls outside the visible mask"
    return None


def composition_suits(mask_kind: str, photo_faces: int, photo_ratio: float) -> str | None:
    """A circle wants one centred portrait. A wide group never fills a circle."""
    if mask_kind == "circle":
        if photo_faces != 1:
            return "a circle needs one centred portrait, not a group"
        if photo_ratio > 1.35:
            return "a wide photo does not suit a circle"
    if mask_kind == "diamond" and photo_faces > 2:
        return "a diamond cannot hold a wide group"
    if mask_kind == "arch" and photo_faces > 2 and photo_ratio > 1.6:
        return "this arch cannot hold that wide group"
    return None


def read_psd_masks(path: Path) -> list[dict]:
    """Pull each photo layer's vector or raster mask. Empty when the file has none."""
    try:
        from psd_tools import PSDImage
    except Exception:
        return []
    if not path.is_file():
        return []
    psd = PSDImage.open(path)
    found = []
    width = max(1, psd.width)
    height = max(1, psd.height)
    for layer in psd.descendants():
        vector = getattr(layer, "vector_mask", None)
        points: list[list[float]] = []
        kind = "polygon"
        if vector is not None and getattr(vector, "paths", None):
            for subpath in vector.paths:
                for knot in getattr(subpath, "knots", []) or []:
                    anchor = getattr(knot, "anchor", None)
                    if anchor is None:
                        continue
                    points.append([float(anchor[0]) / width, float(anchor[1]) / height])
            kind = "polygon"
        mask = getattr(layer, "mask", None)
        if not points and mask is not None:
            try:
                image = mask.topil().convert("L")
            except Exception:
                image = None
            if image is not None:
                points = _contour(image)
                kind = "polygon"
        if len(points) >= 3:
            found.append(
                {
                    "name": getattr(layer, "name", "") or "",
                    "kind": kind,
                    "points": points,
                    "bbox": _bbox(points),
                }
            )
    return found


def _bbox(points: list[list[float]]) -> list[float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]


def _contour(image) -> list[list[float]]:
    import numpy as np

    try:
        import cv2
    except Exception:
        return []
    arr = np.array(image)
    binary = (arr > 128).astype("uint8") * 255
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    contour = max(contours, key=cv2.contourArea)
    h, w = arr.shape[:2]
    approx = cv2.approxPolyDP(contour, 2.0, True)
    return [[float(p[0][0]) / max(1, w), float(p[0][1]) / max(1, h)] for p in approx]
