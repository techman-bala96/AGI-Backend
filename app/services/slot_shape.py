"""Slot shapes for clipping photos: the slot's visible outline from the PSD (or the
Template Creator design), as a polygon mask normalised to the slot's own box.

Pill, rounded and split slots get their real shape, not the bounding rectangle.
The mask format is the one fill_assign and the page renderers already read:
{"kind": "polygon", "points": [[u, v], ...]} or {"kind": "polygon", "parts": [...]}.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[MLZmlz]|-?\d+(?:\.\d+)?(?:e-?\d+)?")


def svg_polygons(path: str | None) -> list[list[tuple[float, float]]]:
    """Polygons of an SVG path that uses only M, L and Z (absolute)."""
    polys: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    nums: list[float] = []
    for tok in _TOKEN.findall(path or ""):
        if tok in "MmLlZz":
            if tok in "Mm" and len(cur) >= 3:
                polys.append(cur)
                cur = []
            elif tok in "Mm":
                cur = []
            if tok in "Zz":
                if len(cur) >= 3:
                    polys.append(cur)
                cur = []
            continue
        nums.append(float(tok))
        if len(nums) == 2:
            cur.append((nums[0], nums[1]))
            nums = []
    if len(cur) >= 3:
        polys.append(cur)
    return polys


def _area(poly: list[tuple[float, float]]) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]))) / 2


def mask_from_path(path: str | None, bbox_norm: dict | None) -> dict | None:
    """Mask in slot-box units from an SVG path in canvas percent. None when it is the plain box."""
    if not path or not bbox_norm:
        return None
    bx = float(bbox_norm.get("x") or 0) * 100
    by = float(bbox_norm.get("y") or 0) * 100
    bw = float(bbox_norm.get("w") or 0) * 100
    bh = float(bbox_norm.get("h") or 0) * 100
    if bw <= 0 or bh <= 0:
        return None
    polys = []
    for poly in svg_polygons(path):
        pts = [[round(min(1.0, max(0.0, (x - bx) / bw)), 4), round(min(1.0, max(0.0, (y - by) / bh)), 4)] for x, y in poly]
        if _area([(p[0], p[1]) for p in pts]) > 0.0005:
            polys.append(pts)
    if not polys:
        return None
    if len(polys) == 1:
        pts = polys[0]
        if len(pts) == 4 and _area([(p[0], p[1]) for p in pts]) > 0.995:
            return None  # the full box: no clipping needed
        return {"kind": "polygon", "points": pts, "source": "visible_shape"}
    # Several pieces (a split slot seen through gaps): union of the pieces.
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    hull = [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]
    return {"kind": "polygon", "points": hull, "parts": [{"op": "add", "points": p} for p in polys], "source": "visible_shape"}


def slot_masks(blueprint: dict, shapes: dict | None) -> dict[str, dict]:
    """slot_name -> mask, from the Template Creator design path or the PSD visible path."""
    out: dict[str, dict] = {}
    for slot in blueprint.get("slots") or []:
        name = slot.get("slot_name")
        if not name:
            continue
        path = slot.get("design_path")
        if not path and shapes and isinstance(shapes.get(name), dict):
            view = shapes[name]
            if view.get("hidden"):
                continue
            path = view.get("path") or view.get("shown") or view.get("outline")
        mask = mask_from_path(path, slot.get("bbox_norm"))
        if mask:
            out[name] = mask
    return out
