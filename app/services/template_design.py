"""Templates made in the Template Creator (no PSD).

A design is a JSON layer stack in canvas pixels. It becomes the same blueprint a PSD upload
produces (slots with bbox, shape and placing | rule | edit), plus a clean preview PNG with
the slots drawn as plain grey frames.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .slot_layer_info import build_info, empty_info

SLOT_GREY = (138, 138, 138, 255)
SHAPES = ("rect", "rounded", "pill", "ellipse")


def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _rgba(value: Any, opacity: float = 1.0) -> tuple[int, int, int, int]:
    text = str(value or "#000000").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    try:
        r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        r, g, b = 0, 0, 0
    return r, g, b, max(0, min(255, round(255 * opacity)))


def slot_radius(layer: dict) -> float:
    w, h = _num(layer.get("w")), _num(layer.get("h"))
    shape = layer.get("shape") or "rect"
    if shape == "pill":
        return min(w, h) / 2
    if shape == "rounded":
        return max(0.0, min(_num(layer.get("radius"), 0), min(w, h) / 2))
    return 0.0


def shape_path_pct(layer: dict, cw: float, ch: float) -> str:
    """SVG path of a slot shape in canvas percent (0..100), for hover / click / tint masks."""
    x, y, w, h = (_num(layer.get(k)) for k in ("x", "y", "w", "h"))
    shape = layer.get("shape") or "rect"
    sx, sy = 100.0 / cw, 100.0 / ch
    if shape == "ellipse":
        pts = []
        for i in range(48):
            t = 2 * math.pi * i / 48
            pts.append(((x + w / 2 + w / 2 * math.cos(t)) * sx, (y + h / 2 + h / 2 * math.sin(t)) * sy))
    else:
        r = slot_radius(layer)
        if r <= 0:
            return f"M{x*sx:.3f} {y*sy:.3f} H{(x+w)*sx:.3f} V{(y+h)*sy:.3f} H{x*sx:.3f} Z"
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for k in range(7):
                a = math.radians(a0 + 15 * k)
                pts.append(((cx + r * math.cos(a)) * sx, (cy + r * math.sin(a)) * sy))
    return "M" + " L".join(f"{px:.3f} {py:.3f}" for px, py in pts) + " Z"


def _slot_name(name: str, index: int, used: set[str]) -> str:
    base = "slot-" + (re.sub(r"[^a-z0-9]+", "-", (name or "slot").lower()).strip("-") or "slot")
    out = base if base not in used else f"{base}-{index + 1}"
    used.add(out)
    return out


def design_to_blueprint(design: dict, category: dict) -> dict:
    canvas = design.get("canvas") or {}
    cw = max(1, int(_num(canvas.get("width"), 8400)))
    chh = max(1, int(_num(canvas.get("height"), 4500)))
    layers = [l for l in (design.get("layers") or []) if isinstance(l, dict)]
    slots = []
    used: set[str] = set()
    for z, layer in enumerate(layers):
        if layer.get("type") != "slot" or layer.get("visible") is False:
            continue
        x, y, w, h = (_num(layer.get(k)) for k in ("x", "y", "w", "h"))
        if w <= 0 or h <= 0:
            continue
        info = layer.get("slot_info") or {}
        fields = {k: (info.get(k) or None) for k in ("placing", "rule", "edit")}
        name = str(layer.get("name") or f"Slot {len(slots) + 1}")
        layer_info = (
            build_info(fields, base_name=name, event=category.get("event"))
            if any(fields.values())
            else empty_info(name)
        )
        slots.append(
            {
                "slot_name": _slot_name(name, len(slots), used),
                "bbox": {"x": round(x), "y": round(y), "w": round(w), "h": round(h)},
                "bbox_norm": {"x": x / cw, "y": y / chh, "w": w / cw, "h": h / chh},
                "instruction_text": None,
                "mask_type": "shape",
                "shape": layer.get("shape") if layer.get("shape") in SHAPES else "rect",
                "radius": slot_radius(layer),
                "rotation": _num(layer.get("rotation")),
                "z_index": z,
                "layer_info": layer_info,
                "design_path": shape_path_pct(layer, cw, chh),
            }
        )
    return {
        "template_id": "design",
        "source": "template_creator",
        "event_type": category.get("event"),
        "orientation": category.get("orientation", "landscape"),
        "sheet_size": category.get("size", "15x28"),
        "canvas": {"width": cw, "height": chh},
        "slots": slots,
        "resolution_dpi": int(_num(canvas.get("dpi"), 300)) or 300,
        "color_mode": "RGB",
        "bit_depth": 8,
        "design": design,
    }


def _font(size: int, weight: Any):
    names = ["DejaVuSans-Bold.ttf" if str(weight) in ("600", "700", "bold") else "DejaVuSans.ttf"]
    for name in names:
        for folder in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", ""):
            try:
                return ImageFont.truetype(str(Path(folder) / name) if folder else name, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_design_preview(design: dict, out: Path, max_width: int = 2400) -> bool:
    """Draw the design (backgrounds, shapes, text) with slots as grey frames. No labels or guides."""
    canvas = design.get("canvas") or {}
    cw = max(1, int(_num(canvas.get("width"), 8400)))
    chh = max(1, int(_num(canvas.get("height"), 4500)))
    scale = min(1.0, max_width / cw)
    W, H = max(1, round(cw * scale)), max(1, round(chh * scale))
    img = Image.new("RGBA", (W, H), _rgba(canvas.get("background") or "#FFFFFF"))
    for layer in design.get("layers") or []:
        if not isinstance(layer, dict) or layer.get("visible") is False:
            continue
        opacity = max(0.0, min(1.0, _num(layer.get("opacity"), 1.0)))
        x, y, w, h = (_num(layer.get(k)) * scale for k in ("x", "y", "w", "h"))
        if w <= 0 or h <= 0:
            continue
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        kind = layer.get("type")
        box = [x, y, x + w, y + h]
        if kind == "text":
            size = max(6, round(_num(layer.get("font_size"), 120) * scale))
            draw.text((x, y), str(layer.get("text") or ""), font=_font(size, layer.get("font_weight")), fill=_rgba(layer.get("color"), opacity))
        else:
            fill = SLOT_GREY if kind == "slot" else _rgba(layer.get("fill") or "#DDDDDD", opacity)
            if kind == "slot":
                fill = (fill[0], fill[1], fill[2], round(255 * opacity))
            shape = layer.get("shape") or "rect"
            stroke_w = round(_num(layer.get("stroke_width")) * scale)
            stroke = _rgba(layer.get("stroke"), opacity) if stroke_w > 0 and layer.get("stroke") else None
            radius = slot_radius({**layer, "w": w, "h": h, "radius": _num(layer.get("radius")) * scale})
            if shape == "ellipse":
                draw.ellipse(box, fill=fill, outline=stroke, width=stroke_w or 0)
            elif radius > 0:
                draw.rounded_rectangle(box, radius=radius, fill=fill, outline=stroke, width=stroke_w or 0)
            else:
                draw.rectangle(box, fill=fill, outline=stroke, width=stroke_w or 0)
        rot = _num(layer.get("rotation"))
        if rot:
            overlay = overlay.rotate(-rot, center=(x + w / 2, y + h / 2))
        img = Image.alpha_composite(img, overlay)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "PNG")
    return True
