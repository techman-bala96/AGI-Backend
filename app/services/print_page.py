"""Print page of one album sheet, drawn the way the PSD design looks.

The page starts from the PSD's own full-size composite (artwork, text, borders,
strokes and paper exactly as designed). Each placed photo is cover-fitted to its
slot box (never stretched) and clipped to the slot's visible shape: the slot's
own shape minus every layer the PSD draws above it, so frames, text and
decorations on top stay on top. A template colour, when the user chose one,
tints the design only, never the photos.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

logger = logging.getLogger(__name__)

_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def psd_base(psd_path: str | Path | None, width: int, height: int, thumbnail: str | Path | None = None) -> Image.Image:
    """The PSD composite at the page size, cached next to the PSD."""
    page = None
    if psd_path and Path(psd_path).is_file():
        psd_path = Path(psd_path)
        cache = psd_path.parent / f"print-base-{width}x{height}.png"
        try:
            if cache.is_file() and cache.stat().st_mtime >= psd_path.stat().st_mtime:
                page = Image.open(cache).convert("RGB")
        except Exception:
            page = None
        if page is None:
            try:
                from psd_tools import PSDImage

                composite = PSDImage.open(str(psd_path)).composite()
                if composite is not None:
                    page = composite.convert("RGB")
                    if page.size != (width, height):
                        page = page.resize((width, height), Image.Resampling.LANCZOS)
                    try:
                        page.save(cache, "PNG", compress_level=1)
                    except Exception:
                        pass
            except Exception:
                logger.exception("Could not composite %s for the print page", psd_path)
                page = None
    if page is None and thumbnail and Path(thumbnail).is_file():
        page = Image.open(thumbnail).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    if page is None:
        page = Image.new("RGB", (width, height), (255, 255, 255))
    return page


def path_mask(path: str | None, width: int, height: int) -> Image.Image | None:
    """Rasterise an SVG path in canvas percent (M x y L x y ... Z), even-odd fill."""
    if not path:
        return None
    mask = None
    for chunk in path.split("M")[1:]:
        nums = [float(n) for n in _NUM.findall(chunk)]
        pts = [(nums[i] / 100 * width, nums[i + 1] / 100 * height) for i in range(0, len(nums) - 1, 2)]
        if len(pts) < 3:
            continue
        part = Image.new("1", (width, height), 0)
        ImageDraw.Draw(part).polygon(pts, fill=1)
        mask = part if mask is None else ImageChops.logical_xor(mask, part)
    return mask.convert("L") if mask is not None else None


def tint_design(page: Image.Image, colour: tuple[int, int, int] | None, windows: list[Image.Image]) -> Image.Image:
    """Multiply the template colour over the design, outside every slot window."""
    if not colour:
        return page
    tinted = ImageChops.multiply(page, Image.new("RGB", page.size, colour))
    keep = Image.new("L", page.size, 0)
    for window in windows:
        keep = ImageChops.lighter(keep, window)
    return Image.composite(page, tinted, keep)


def cover_fit(photo: Image.Image, crop: dict | None, width: int, height: int) -> Image.Image:
    """Crop (x, y, width, height in percent of the photo), then cover the box without stretching."""
    im = photo.convert("RGB")
    if crop and float(crop.get("width") or 0) > 0 and float(crop.get("height") or 0) > 0:
        w, h = im.size
        x = max(0, int(float(crop.get("x") or 0) / 100 * w))
        y = max(0, int(float(crop.get("y") or 0) / 100 * h))
        cw = max(1, min(int(round(float(crop["width"]) / 100 * w)), w - x))
        ch = max(1, min(int(round(float(crop["height"]) / 100 * h)), h - y))
        im = im.crop((x, y, x + cw, y + ch))
    return ImageOps.fit(im, (max(1, width), max(1, height)), Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def place(page: Image.Image, photo: Image.Image, box: tuple[int, int, int, int], window: Image.Image | None) -> None:
    """Paste a fitted photo at its slot box, clipped to the visible window when known."""
    x, y, w, h = box
    if window is None:
        page.paste(photo, (x, y))
        return
    page.paste(photo, (x, y), window.crop((x, y, x + w, y + h)))


def hex_colour(value: str | None) -> tuple[int, int, int] | None:
    s = str(value or "").strip()
    if not s:
        return None
    if s.startswith("#") and len(s) == 7:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
        except ValueError:
            return None
    parts = [p.strip() for p in s.split(",")]
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return tuple(max(0, min(255, int(p))) for p in parts)  # type: ignore[return-value]
    return None
