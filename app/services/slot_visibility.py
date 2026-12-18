"""Visible shape of each slot on the slot rules preview.

A slot can sit behind other layers (a big background photo under smaller
frames). Its hover/selected highlight must show only the part that is
actually visible: the slot's own shape, minus every visible layer drawn
above it in the PSD stacking order. The result is returned as one SVG path
in canvas percent (0-100), so the page can clip the slot's hit area and
highlight to it. Hidden layers and hidden groups are left out.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_EDGE = 1400  # mask resolution along the long side
_ALPHA_ON = 96  # alpha at or above this covers what is below
_VERSION = 4


def _base_name(name: str) -> str:
    return str(name or "").split("||", 1)[0].strip()


def _walk(layers: Any, parent_visible: bool, out: list) -> None:
    for layer in layers:
        visible = parent_visible and bool(layer.is_visible())
        if layer.is_group():
            _walk(layer, visible, out)
        else:
            out.append((layer, visible))


def _bezier(p0, p1, p2, p3, steps: int = 12):
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        pts.append((
            u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
            u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1],
        ))
    return pts


def _vector_mask_image(layer: Any, width: int, height: int, sx: float, sy: float):
    import cv2
    import numpy as np

    vm = layer.vector_mask
    if vm is None or getattr(vm, "disabled", False):
        return None
    img = np.zeros((height, width), np.uint8)
    for path in vm.paths:
        knots = list(path)
        if len(knots) < 2:
            continue
        pts = []
        for i, k in enumerate(knots):
            a = (k.anchor[1] * width * sx / sx, k.anchor[0] * height)
            pts.append(a)
        poly = []
        n = len(knots)
        for i in range(n):
            k0 = knots[i]
            k1 = knots[(i + 1) % n]
            p0 = (k0.anchor[1] * width, k0.anchor[0] * height)
            c0 = (k0.leaving[1] * width, k0.leaving[0] * height)
            c1 = (k1.preceding[1] * width, k1.preceding[0] * height)
            p1 = (k1.anchor[1] * width, k1.anchor[0] * height)
            poly.append(p0)
            if c0 != p0 or c1 != p1:
                poly.extend(_bezier(p0, c0, c1, p1))
        op = int(getattr(path, "operation", 1) or 0)
        arr = np.array([[int(round(x)), int(round(y))] for x, y in poly], np.int32)
        if op in (0, 3) and img.any():  # exclude / subtract
            cv2.fillPoly(img, [arr], 0)
        elif op == 2 and img.any():  # intersect
            tmp = np.zeros_like(img)
            cv2.fillPoly(tmp, [arr], 255)
            img = cv2.bitwise_and(img, tmp)
        else:
            cv2.fillPoly(img, [arr], 255)
    if getattr(vm, "inverted", False):
        img = 255 - img
    return img


def _pixel_alpha_image(layer: Any, width: int, height: int, sx: float, sy: float):
    import cv2
    import numpy as np
    from PIL import Image

    im = layer.topil()
    if im is None:
        return None
    if "A" in im.getbands():
        alpha = im.getchannel("A")
    else:
        alpha = Image.new("L", im.size, 255)
    if layer.has_mask():
        try:
            m = layer.mask.topil()
            if m is not None:
                mm = Image.new("L", im.size, int(getattr(layer.mask, "background_color", 0) or 0))
                mm.paste(m, (layer.mask.left - layer.left, layer.mask.top - layer.top))
                alpha = Image.fromarray((np.asarray(alpha, np.uint16) * np.asarray(mm, np.uint16) // 255).astype(np.uint8))
        except Exception:
            pass
    a = np.asarray(alpha, np.uint8)
    x0 = int(round(layer.left * sx))
    y0 = int(round(layer.top * sy))
    w = max(1, int(round(layer.width * sx)))
    h = max(1, int(round(layer.height * sy)))
    a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)
    out = np.zeros((height, width), np.uint8)
    xs0, ys0 = max(0, x0), max(0, y0)
    xs1, ys1 = min(width, x0 + w), min(height, y0 + h)
    if xs1 > xs0 and ys1 > ys0:
        out[ys0:ys1, xs0:xs1] = a[ys0 - y0:ys1 - y0, xs0 - x0:xs1 - x0]
    return out


def _coverage(layer: Any, width: int, height: int, sx: float, sy: float):
    import numpy as np

    img = None
    try:
        img = _pixel_alpha_image(layer, width, height, sx, sy)
    except Exception:
        img = None
    if img is None:
        try:
            img = _vector_mask_image(layer, width, height, sx, sy)
        except Exception:
            img = None
    if img is None:
        img = np.zeros((height, width), np.uint8)
        x0, y0 = max(0, int(layer.left * sx)), max(0, int(layer.top * sy))
        x1, y1 = min(width, int(layer.right * sx)), min(height, int(layer.bottom * sy))
        if x1 > x0 and y1 > y0:
            img[y0:y1, x0:x1] = 255
    op = int(getattr(layer, "opacity", 255) or 0)
    if op < 255:
        img = (img.astype(np.uint16) * op // 255).astype(np.uint8)
    return img >= _ALPHA_ON


def _iou(a: dict, b: tuple) -> float:
    ax0, ay0, ax1, ay1 = a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]
    bx0, by0, bx1, by1 = b
    ix = max(0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    union = a["w"] * a["h"] + max(0, bx1 - bx0) * max(0, by1 - by0) - inter
    return inter / union if union > 0 else 0.0


def _path_from_mask(mask, sx: float, sy: float, cw: int, ch: int) -> str:
    import cv2
    import numpy as np

    m = (mask.astype(np.uint8)) * 255
    contours, _ = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    parts = []
    for c in contours:
        c = cv2.approxPolyDP(c, 1.2, True).reshape(-1, 2)
        if len(c) < 3:
            continue
        pts = [((x + 0.5) / sx / cw * 100, (y + 0.5) / sy / ch * 100) for x, y in c]
        parts.append("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + " Z")
    return " ".join(parts)


def cached_visible_paths(psd_path: str | Path | None, blueprint: dict) -> dict[str, dict]:
    """visible_paths, cached in a JSON file next to the stored PSD."""
    import json

    if not psd_path:
        return {}
    psd_path = Path(psd_path)
    if not psd_path.exists():
        return {}
    cache = psd_path.parent / "slot-visible.json"
    stamp = int(psd_path.stat().st_mtime)
    try:
        if cache.exists():
            data = json.loads(cache.read_text())
            if data.get("version") == _VERSION and data.get("stamp") == stamp:
                return data.get("slots") or {}
    except Exception:
        pass
    try:
        slots = visible_paths(psd_path, blueprint)
    except Exception:
        logger.exception("Could not work out visible slot shapes for %s", psd_path)
        return {}
    try:
        cache.write_text(json.dumps({"version": _VERSION, "stamp": stamp, "slots": slots}))
    except Exception:
        pass
    return slots


def visible_paths(psd_path: str | Path, blueprint: dict) -> dict[str, dict]:
    """slot_name -> {"path": svg path in canvas %, "stack": paint order, "hidden": bool}."""
    import numpy as np
    from psd_tools import PSDImage

    psd = PSDImage.open(str(psd_path))
    cw, ch = int(psd.width), int(psd.height)
    scale = min(1.0, _EDGE / max(cw, ch, 1))
    width, height = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    sx, sy = width / cw, height / ch
    flat: list = []
    _walk(psd, True, flat)
    cov = [(_coverage(l, width, height, sx, sy) if vis else None) for l, vis in flat]

    slots = list(blueprint.get("slots") or [])
    # Match each blueprint slot to its PSD layer: same base name, closest box.
    used: set[int] = set()
    match: dict[str, int | None] = {}
    for slot in slots:
        part = slot.get("split_from")
        if part:
            # A piece of a layer that was split: share the parent layer.
            want = _base_name(part.get("layer") or "")
            match[slot.get("slot_name") or ""] = next(
                (i for i, (layer, _v) in enumerate(flat) if _base_name(layer.name) == want), None
            )
            continue
        info = slot.get("layer_info") or {}
        want = _base_name(info.get("base_name") or (slot.get("slot_brief") or {}).get("raw_layer_name") or "")
        bb = slot.get("bbox") or {}
        best, best_score = None, -1.0
        for i, (layer, _vis) in enumerate(flat):
            if i in used or _base_name(layer.name) != want:
                continue
            score = _iou(bb, tuple(layer.bbox))
            if score > best_score:
                best, best_score = i, score
        if best is None:
            for i, (layer, _vis) in enumerate(flat):
                if i in used:
                    continue
                score = _iou(bb, tuple(layer.bbox))
                if score > best_score:
                    best, best_score = i, score
        if best is not None:
            used.add(best)
        match[slot.get("slot_name") or ""] = best

    slot_layers = {i for i in match.values() if i is not None}
    out: dict[str, dict] = {}
    for slot in slots:
        name = slot.get("slot_name") or ""
        idx = match.get(name)
        if idx is None:
            continue
        layer, vis = flat[idx]
        if not vis or cov[idx] is None:
            out[name] = {"path": "", "stack": idx, "hidden": True}
            continue
        own_shape = cov[idx].copy()
        own = cov[idx].copy()
        part = slot.get("split_from")
        if part:
            from .slot_split import component_masks

            pieces = component_masks(cov[idx])
            k = int(part.get("part") or 0) - 1
            if not (0 <= k < len(pieces)):
                continue
            own_shape = pieces[k].copy()
            own = pieces[k].copy()
        bb = slot.get("bbox") or {}
        # keep to the slot box the page draws
        x0, y0 = max(0, int(bb.get("x", 0) * sx)), max(0, int(bb.get("y", 0) * sy))
        x1 = min(width, int(round((bb.get("x", 0) + bb.get("w", 0)) * sx)))
        y1 = min(height, int(round((bb.get("y", 0) + bb.get("h", 0)) * sy)))
        box = np.zeros_like(own)
        box[y0:y1, x0:x1] = True
        own &= box
        own_shape &= box
        for j in range(idx + 1, len(flat)):
            if cov[j] is not None:
                own &= ~cov[j]
        # Only other slots drawn above hide this slot's outline and tint.
        # Text and small decorations on top are ignored. The frames on top are
        # closed first, so the thin gaps between neighbouring frames count as
        # covered and the slot's edge does not show as a dash inside a gap.
        import cv2
        above = np.zeros_like(own_shape)
        for j in slot_layers:
            if j > idx and cov[j] is not None:
                above |= cov[j]
        k = max(3, int(round(width * 0.025)) | 1)
        closed = cv2.morphologyEx(above.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)) > 0
        shown = own_shape & ~closed
        out[name] = {
            "path": _path_from_mask(own, sx, sy, cw, ch),
            # the slot's own outer edge, before anything on top is cut away
            "outline": _path_from_mask(own_shape, sx, sy, cw, ch),
            # where the slot is not hidden under slots drawn above it
            "shown": _path_from_mask(shown, sx, sy, cw, ch),
            "stack": idx,
            "hidden": False,
        }
    return out
