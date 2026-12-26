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
    """Hair crown, ears, shoulders and hands.

    Only treat a head as cut off by the photo when the detected face box itself
    leaves the frame; when y >= 0, clamp the heuristic hair-crown estimate to
    0.0 so people standing near the top of a 16:9 frame still get full-cover
    framing instead of falsely failing mask checks.
    """
    x, y, w, h = face
    cx = x + w / 2
    crown_y = max(0.0, y - 0.55 * h) if y >= 0 else y - 0.55 * h
    crown = (cx, crown_y)
    ears = [(x - 0.12 * w, y + 0.45 * h), (x + w + 0.12 * w, y + 0.45 * h)]
    shoulders = [(cx - 0.55 * w, y + h + 0.22 * h), (cx + 0.55 * w, y + h + 0.22 * h)]
    chin = (cx, y + h)
    kept = [crown]
    for px, py in (*ears, chin, *shoulders):
        if 0 <= px <= width and 0 <= py <= height:
            kept.append((px, py))
    return kept


def fold_u(x_pct: float, width_pct: float) -> float | None:
    """Slot-local position of the page fold when this one window crosses it."""
    if width_pct <= 0:
        return None
    if x_pct < 50 < x_pct + width_pct:
        return (50 - x_pct) / width_pct
    return None


def face_on_fold(
    faces: list[tuple[float, float, float, float]],
    crop: tuple[float, float, float, float],
    fold: float,
    *,
    band: float = 0.08,
) -> str | None:
    """A face whose centre lands on the fold cannot fill a gutter-crossing window."""
    for x, y, w, h in faces:
        u, _v = crop_to_slot(x + w / 2, y + h / 2, crop)
        if abs(u - fold) <= band:
            return "a face sits on the fold"
    return None


def crop_to_slot(px: float, py: float, crop: tuple[float, float, float, float]) -> Point:
    x, y, w, h = crop
    return ((px - x) / w, (py - y) / h)


def head_chin_points(
    face: tuple[float, float, float, float],
    width: int,
    height: int,
    *,
    crown_factor: float = 0.42,
    chin_factor: float = 0.12,
) -> list[Point]:
    """Portrait clearance points that must never be clipped: hair crown, upper-head
    sides, ears, chin, and upper neck just below the chin."""
    x, y, w, h = face
    cx = x + w / 2
    crown_y = max(0.0, y - crown_factor * h) if y >= 0 else y - crown_factor * h
    chin_y = min(float(height), y + h + chin_factor * h)
    raw = [
        (cx, crown_y),
        (x, max(0.0, y - 0.20 * h) if y >= 0 else y - 0.20 * h),
        (x + w, max(0.0, y - 0.20 * h) if y >= 0 else y - 0.20 * h),
        (x - 0.08 * w, y + 0.45 * h),
        (x + w + 0.08 * w, y + 0.45 * h),
        (cx, chin_y),
        (x + 0.20 * w, y + h),
        (x + 0.80 * w, y + h),
    ]
    pts: list[Point] = []
    for px, py in raw:
        px = min(max(0.0, px), float(width)) if (0 <= x and x + w <= width) else px
        pts.append((px, py))
    return pts


def head_chin_clearance(
    faces: list[tuple[float, float, float, float]],
    width: int,
    height: int,
    crop: tuple[float, float, float, float],
    mask_points: list[list[float]] | None,
    *,
    margin: float = 0.02,
    parts: list[dict] | None = None,
    crown_factor: float = 0.42,
    chin_factor: float = 0.12,
) -> tuple[bool, float]:
    """Check whether every face's hair crown, ears, and chin/upper-neck sit cleanly
    inside both the crop rectangle and the slot's visible mask polygon.

    Returns (ok, severity) where severity == 0.0 when ok and > 0.0 (normalised
    overflow fraction) when any crown, ear, or chin is clipped.
    """
    poly = [(p[0], p[1]) for p in (mask_points or [])]
    if not parts and len(poly) < 3:
        poly = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    cx, cy, cw, ch = crop
    if cw <= 0 or ch <= 0:
        return (False, 1.0)
    worst = 0.0
    edge_eps = 0.015
    for face in faces:
        for px, py in head_chin_points(face, width, height, crown_factor=crown_factor, chin_factor=chin_factor):
            if py < 0 or px < 0 or px > width:
                worst = max(worst, 0.25)
                continue
            u, v = crop_to_slot(px, py, crop)
            over = max(0.0, -u, u - 1.0, -v, v - 1.0)
            if over > 0.005:
                worst = max(worst, over)
                continue
            at_photo_edge = (
                (cy <= 0.5 and v < margin)
                or (cx <= 0.5 and u < margin)
                or (cx + cw >= width - 0.5 and u > 1 - margin)
                or (cy + ch >= height - 0.5 and v > 1 - margin)
            )
            tu, tv = u, v
            if cx <= 0.5 and tu < edge_eps:
                tu = edge_eps
            if cx + cw >= width - 0.5 and tu > 1.0 - edge_eps:
                tu = 1.0 - edge_eps
            if cy <= 0.5 and tv < edge_eps:
                tv = edge_eps
            if cy + ch >= height - 0.5 and tv > 1.0 - edge_eps:
                tv = 1.0 - edge_eps
            if not _inside_visible(tu, tv, poly, parts, 0.0 if at_photo_edge else margin):
                # Measure vertical or horizontal proximity to edge when clipped by polygon/margin
                edge_gap = max(0.0, margin - v, v - (1.0 - margin), margin - u, u - (1.0 - margin))
                worst = max(worst, max(0.05, edge_gap))
    return (worst == 0.0, worst)


def people_inside_mask(
    faces: list[tuple[float, float, float, float]],
    width: int,
    height: int,
    crop: tuple[float, float, float, float],
    mask_points: list[list[float]],
    *,
    headroom: float = 0.04,
    parts: list[dict] | None = None,
) -> str | None:
    """None when every visible head, ear and shoulder lies inside the visible mask."""
    poly = [(p[0], p[1]) for p in (mask_points or [])]
    if not parts and len(poly) < 3:
        return "slot has no mask"
    for face in faces:
        for px, py in body_points(face, width, height):
            if py < 0 or px < 0 or px > width:
                return "the photo already cuts the hair or an ear"
            u, v = crop_to_slot(px, py, crop)
            if u < -0.02 or v < -0.02 or u > 1.02 or v > 1.02:
                return "the crop cuts hair, an ear or a shoulder"
            # Where the crop runs to the photo's own edge, a head close to that edge
            # was shot that way; the crop does not cut it, so only require it inside.
            cx, cy, cw, ch = crop
            at_photo_edge = (
                (cy <= 0.5 and v < headroom)
                or (cx <= 0.5 and u < headroom)
                or (cx + cw >= width - 0.5 and u > 1 - headroom)
                or (cy + ch >= height - 0.5 and v > 1 - headroom)
            )
            # PSD contour polygons often sit ~0.5-1% inside [0, 1]. When the crop
            # already reaches the photo's own edge, nudge points at that edge inward
            # by a tiny contour tolerance so full-cover crops are not rejected.
            edge_eps = 0.015
            tu, tv = u, v
            if cx <= 0.5 and tu < edge_eps:
                tu = edge_eps
            if cx + cw >= width - 0.5 and tu > 1.0 - edge_eps:
                tu = 1.0 - edge_eps
            if cy <= 0.5 and tv < edge_eps:
                tv = edge_eps
            if cy + ch >= height - 0.5 and tv > 1.0 - edge_eps:
                tv = 1.0 - edge_eps
            if not _inside_visible(tu, tv, poly, parts, 0.0 if at_photo_edge else headroom):
                return "a head or hand falls outside the visible mask"
    return None


def _inside_visible(u: float, v: float, poly: list[Point], parts: list[dict] | None, margin: float) -> bool:
    """Union of add parts, then subtraction. A single polygon is the simple case."""
    if not parts:
        return point_in_polygon(u, v, poly, margin=margin)
    added = False
    for part in parts:
        ring = [(float(p[0]), float(p[1])) for p in part.get("points") or []]
        if len(ring) < 3:
            continue
        hit = point_in_polygon(u, v, ring, margin=0 if part.get("op") == "subtract" else margin)
        if part.get("op") == "subtract" and hit:
            return False
        if part.get("op") != "subtract" and hit:
            added = True
    return added


def shared_seams(parts: list[dict]) -> list[tuple]:
    """Edges where two added rectangles meet. A face must not sit on that seam."""
    rects = []
    for part in parts:
        if part.get("op") == "subtract":
            continue
        xs = [float(p[0]) for p in part.get("points") or []]
        ys = [float(p[1]) for p in part.get("points") or []]
        if xs and ys:
            rects.append((min(xs), min(ys), max(xs), max(ys)))
    seams = []
    for i, a in enumerate(rects):
        for b in rects[i + 1 :]:
            for edge in (a[0], a[2]):
                if abs(edge - b[0]) < 1e-4 or abs(edge - b[2]) < 1e-4:
                    y0, y1 = max(a[1], b[1]), min(a[3], b[3])
                    if y1 - y0 > 0.02:
                        seams.append(("v", edge, y0, y1))
            for edge in (a[1], a[3]):
                if abs(edge - b[1]) < 1e-4 or abs(edge - b[3]) < 1e-4:
                    x0, x1 = max(a[0], b[0]), min(a[2], b[2])
                    if x1 - x0 > 0.02:
                        seams.append(("h", edge, x0, x1))
    return seams


def face_on_seam(
    faces: list[tuple[float, float, float, float]],
    crop: tuple[float, float, float, float],
    seams: list[tuple],
    *,
    band: float = 0.045,
) -> str | None:
    for x, y, w, h in faces:
        u, v = crop_to_slot(x + w / 2, y - 0.45 * h, crop)
        for kind, pos, a, b in seams:
            if kind == "v" and abs(u - pos) <= band and a - band <= v <= b + band:
                return "a face sits on the seam between joined slots"
            if kind == "h" and abs(v - pos) <= band and a - band <= u <= b + band:
                return "a face sits on the seam between joined slots"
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
