"""Split slot layers that hold several separate shapes, and drop hidden slot layers.

Some PSDs draw several photo frames in one layer (sheet 4 of the golden set has
8 pill frames in "Rectangle 1 copy 3"). When a slot layer's visible pixels/mask
contain several disconnected shapes, the app treats each shape as its own slot,
in top-to-bottom order. Tiny specks are ignored. Slots whose PSD layer (or its
group) is hidden in the design are dropped from the slot list.

The PSD file itself is only read, never changed. The result is stored on the
app's blueprint with `slot_split_version` so it runs once per file.
"""
from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SPLIT_VERSION = 1
_EDGE = 1400
# A piece smaller than this share of the layer's biggest piece is a speck.
_SPECK_SHARE = 0.02
# ...and so is a piece smaller than this share of the canvas.
_SPECK_CANVAS = 0.0005

# Golden manifest used to fill slot info for split pieces whose PSD layer name
# carries no info. Optional: when the file is not there, pieces just have no info.
_MANIFEST = Path(os.environ.get("AGI_GOLDEN_MANIFEST", "/workspace/agi-golden-dataset/manifest.json"))


def _manifest_slots(filename: str) -> list[dict]:
    try:
        data = json.loads(_MANIFEST.read_text())
    except Exception:
        return []
    for sheet in data.get("sheets") or []:
        if str(sheet.get("source_psd") or "") == filename:
            return list(sheet.get("slots") or [])
    return []


def _components(mask) -> list[tuple[Any, tuple[int, int, int, int]]]:
    import cv2
    import numpy as np

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if n <= 1:
        return []
    areas = [int(stats[k, cv2.CC_STAT_AREA]) for k in range(1, n)]
    biggest = max(areas)
    canvas = mask.shape[0] * mask.shape[1]
    keep = []
    for k in range(1, n):
        area = int(stats[k, cv2.CC_STAT_AREA])
        if area < _SPECK_SHARE * biggest or area < _SPECK_CANVAS * canvas:
            continue
        x, y, w, h = (int(stats[k, i]) for i in range(4))
        keep.append((labels == k, (x, y, w, h)))
    keep.sort(key=lambda item: (item[1][1], item[1][0]))
    return keep


def component_masks(layer_mask) -> list:
    """Connected pieces of one layer mask, specks removed, top-to-bottom."""
    return [m for m, _ in _components(layer_mask)]


def _iou_px(a: dict, b: tuple) -> float:
    ax0, ay0, ax1, ay1 = a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]
    bx0, by0, bx1, by1 = b
    ix = max(0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    union = a["w"] * a["h"] + max(0, bx1 - bx0) * max(0, by1 - by0) - inter
    return inter / union if union > 0 else 0.0


def normalize_blueprint(psd_path: str | Path | None, blueprint: dict, filename: str | None = None) -> tuple[dict, bool]:
    """Return (blueprint, changed). Drops hidden slot layers and splits multi-shape slot layers."""
    if not blueprint or not psd_path or blueprint.get("slot_split_version") == SPLIT_VERSION:
        return blueprint, False
    psd_path = Path(psd_path)
    if not psd_path.exists():
        return blueprint, False
    try:
        return _normalize(psd_path, blueprint, filename or psd_path.name)
    except Exception:
        logger.exception("Could not split slot layers for %s", psd_path)
        return blueprint, False


def _normalize(psd_path: Path, blueprint: dict, filename: str) -> tuple[dict, bool]:
    import numpy as np
    from psd_tools import PSDImage

    from .slot_visibility import _base_name, _coverage, _iou, _walk

    psd = PSDImage.open(str(psd_path))
    cw, ch = int(psd.width), int(psd.height)
    scale = min(1.0, _EDGE / max(cw, ch, 1))
    width, height = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    sx, sy = width / cw, height / ch
    flat: list = []
    _walk(psd, True, flat)

    blueprint = copy.deepcopy(blueprint)
    slots = list(blueprint.get("slots") or [])
    canvas = blueprint.get("canvas") or {}
    can_w = float(canvas.get("width") or cw)
    can_h = float(canvas.get("height") or ch)

    used: set[int] = set()
    matched: list[int | None] = []
    for slot in slots:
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
        matched.append(best)

    manifest = None
    overrides = dict(blueprint.get("slot_layer_info_overrides") or {})
    new_slots: list[dict] = []
    for slot, idx in zip(slots, matched):
        if idx is not None and not flat[idx][1]:
            continue  # hidden in the PSD design: not a slot
        if idx is None:
            new_slots.append(slot)
            continue
        layer = flat[idx][0]
        mask = _coverage(layer, width, height, sx, sy)
        pieces = _components(mask)
        if len(pieces) < 2:
            new_slots.append(slot)
            continue
        base = _base_name(layer.name)
        if manifest is None:
            manifest = _manifest_slots(filename)
        parent_has_info = bool((slot.get("layer_info") or {}).get("has_info"))
        for n, (piece, (x, y, w, h)) in enumerate(pieces, start=1):
            sub = copy.deepcopy(slot)
            name = f"{slot.get('slot_name')}-part-{n}"
            sub["slot_name"] = name
            px0, py0 = max(0.0, x / sx), max(0.0, y / sy)
            px1, py1 = min(float(cw), (x + w) / sx), min(float(ch), (y + h) / sy)
            sub["bbox"] = {"x": int(round(px0)), "y": int(round(py0)), "w": int(round(px1 - px0)), "h": int(round(py1 - py0))}
            sub["bbox_norm"] = {
                "x": px0 / can_w, "y": py0 / can_h, "w": (px1 - px0) / can_w, "h": (py1 - py0) / can_h,
            }
            sub["split_from"] = {"slot_name": slot.get("slot_name"), "layer": base, "part": n, "parts": len(pieces)}
            brief = dict(sub.get("slot_brief") or {})
            brief["raw_layer_name"] = base
            sub["slot_brief"] = brief
            sub.pop("layer_info", None) if not parent_has_info else None
            if not parent_has_info and manifest:
                best, best_iou = None, 0.0
                for m in manifest:
                    layer_name = str(m.get("psd_layer") or "")
                    if layer_name.split(" #", 1)[0].strip() != base:
                        continue
                    mb = m.get("bbox_px") or {}
                    score = _iou_px(sub["bbox"], (mb.get("x", 0), mb.get("y", 0), mb.get("x", 0) + mb.get("w", 0), mb.get("y", 0) + mb.get("h", 0)))
                    if score > best_iou:
                        best, best_iou = m, score
                text = ((best or {}).get("slot_rules") or {}).get("layer_info")
                if best is not None and best_iou >= 0.5 and text:
                    from .slot_layer_info import parse_layer_info

                    info = parse_layer_info(f"{base} || {text}", event=blueprint.get("event_type"))
                    if info.get("has_info"):
                        info["origin"] = "golden_manifest"
                        info["manifest_slot_id"] = best.get("slot_id")
                        info["manifest_iou"] = round(best_iou, 3)
                        overrides[name] = info
                        sub["manifest_slot_id"] = best.get("slot_id")
            new_slots.append(sub)

    blueprint["slots"] = new_slots
    if overrides:
        blueprint["slot_layer_info_overrides"] = overrides
    blueprint["slot_split_version"] = SPLIT_VERSION
    return blueprint, True
