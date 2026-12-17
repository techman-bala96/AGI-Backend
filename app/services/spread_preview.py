"""Render a spread preview from the PSD itself.

The print canvas is drawn at a screen size. Real layer pixels stay. Empty
slot windows, which composite as the paper colour, are opened so the layout
is visible. A designed PSD keeps whatever art is already in those windows.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageStat

_PAPER = (226, 214, 198)
_INK = (20, 17, 15)
_WINDOW = (27, 23, 20)
_RULE = (246, 185, 59)
_LABEL = (243, 238, 230)
_MAX_EDGE = 1400


def render_spread_preview(psd_path: Path, blueprint: dict | None, destination: Path) -> bool:
    blueprint = blueprint or {}
    canvas = blueprint.get("canvas") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    base: Image.Image | None = None
    try:
        from psd_tools import PSDImage

        psd = PSDImage.open(psd_path)
        width = width or int(psd.width)
        height = height or int(psd.height)
        composite = psd.composite()
        if composite is not None:
            base = composite.convert("RGB")
            width, height = base.size
    except Exception:
        base = None
    if width < 1 or height < 1:
        return False
    scale = min(1.0, _MAX_EDGE / max(width, height))
    preview_w = max(1, int(width * scale))
    preview_h = max(1, int(height * scale))
    if base is not None:
        # The admin preview shows the PSD design exactly: no fold line, slot
        # fills, outlines or labels. The page draws a slot outline on hover.
        # Box-reduce the 8400 px composite by a whole factor first (fast, exact
        # averaging), then a short LANCZOS pass to the preview size.
        factor = max(1, min(base.width // max(preview_w, 1), base.height // max(preview_h, 1)))
        if factor > 1:
            base = base.reduce(factor)
        image = base.resize((preview_w, preview_h), Image.Resampling.LANCZOS)
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, "PNG")
        return True
    image = Image.new("RGB", (preview_w, preview_h), _PAPER)
    draw = ImageDraw.Draw(image)
    _fold(draw, preview_w, preview_h)
    font = _font(max(12, preview_w // 70))
    for slot in blueprint.get("slots") or []:
        box = _box(slot, width, height, preview_w, preview_h)
        if box is None:
            continue
        if _window_is_blank(image, box):
            draw.rectangle(box, fill=_WINDOW)
        stroke = max(2, preview_w // 420)
        draw.rectangle(box, outline=_RULE, width=stroke)
        label = _label(slot)
        if label:
            draw.text((box[0] + 10, box[1] + 8), label, fill=_LABEL, font=font)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "PNG")
    return True


def _fold(draw: ImageDraw.ImageDraw, width: int, height: int) -> None:
    weight = max(1, min(width, height) // 700)
    if width >= height:
        x = width // 2
        draw.line([(x, 0), (x, height)], fill=_INK, width=weight)
    else:
        y = height // 2
        draw.line([(0, y), (width, y)], fill=_INK, width=weight)


def _box(slot: dict, width: int, height: int, preview_w: int, preview_h: int) -> tuple[int, int, int, int] | None:
    norm = slot.get("bbox_norm") or {}
    bbox = slot.get("bbox") or {}
    if norm:
        x = float(norm.get("x") or 0)
        y = float(norm.get("y") or 0)
        w = float(norm.get("w") or 0)
        h = float(norm.get("h") or 0)
    elif bbox and width and height:
        x = float(bbox.get("x") or 0) / width
        y = float(bbox.get("y") or 0) / height
        w = float(bbox.get("w") or 0) / width
        h = float(bbox.get("h") or 0) / height
    else:
        return None
    if w <= 0 or h <= 0:
        return None
    return (
        int(x * preview_w),
        int(y * preview_h),
        int((x + w) * preview_w),
        int((y + h) * preview_h),
    )


def _window_is_blank(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    x0, y0, x1, y1 = box
    if x1 - x0 < 4 or y1 - y0 < 4:
        return False
    crop = image.crop((x0, y0, x1, y1)).resize((12, 12))
    stat = ImageStat.Stat(crop)
    return max(stat.stddev) < 8


def _label(slot: dict) -> str:
    brief = slot.get("slot_brief") or {}
    chapter = str(brief.get("chapter") or "").replace("_", " ").strip()
    shot = str(brief.get("shot_type") or brief.get("scene_type") or "").replace("_", " ").strip()
    if chapter and shot and shot.lower() not in chapter.lower():
        text = f"{chapter} · {shot}"
    else:
        text = chapter or shot or str(slot.get("slot_name") or "").replace("_", " ").replace("-", " ")
    return text[:42].strip().capitalize()


def _font(size: int) -> ImageFont.ImageFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()
