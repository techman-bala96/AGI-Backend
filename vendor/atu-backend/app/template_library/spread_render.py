"""Draw a designed catalog spread as a preview image.

Photographs are cropped from the head-safe window and resized with the same aspect
as the slot, so nothing is stretched. Slots of a spread flagged for manual review
are drawn as dashed placeholders with the reason; they are never filled with a bad
crop. These previews are screen-sized. Nothing here is a 300 dpi print master.
"""
from __future__ import annotations

import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.template_library.album_engine import EVENT_THEME, SAMPLES, Page

FONTS = Path(__file__).resolve().parents[2] / "fixtures" / "fonts"


@lru_cache(maxsize=64)
def _font(name: str, size: int, weight: str | None = None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONTS / name), max(6, size))
    if weight:
        try:
            font.set_variation_by_name(weight)
        except Exception:
            pass
    return font


@lru_cache(maxsize=128)
def _source(file: str) -> Image.Image:
    return Image.open(SAMPLES / file).convert("RGB")


@lru_cache(maxsize=32)
def _paper(width: int, height: int, color: tuple[int, int, int], grain: bool) -> Image.Image:
    base = Image.new("RGB", (width, height), color)
    if not grain:
        return base
    rnd = random.Random(width * 31 + height)
    noise = Image.effect_noise((max(8, width // 3), max(8, height // 3)), 10).resize((width, height), Image.Resampling.BILINEAR)
    noise = noise.filter(ImageFilter.GaussianBlur(1.2))
    tint = Image.merge("RGB", (noise, noise, noise))
    _ = rnd
    return Image.blend(base, Image.composite(tint, base, Image.new("L", (width, height), 18)), 0.35)


def _mix(a, b, t):
    return tuple(int(round(x * (1 - t) + y * t)) for x, y in zip(a, b))


def _spaced(draw, xy, text, font, fill, tracking):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + tracking
    return x


def _spaced_len(draw, text, font, tracking):
    return sum(draw.textlength(ch, font=font) + tracking for ch in text) - tracking


def _dashed(draw, box, color, width, dash):
    x0, y0, x1, y1 = box
    for x in range(int(x0), int(x1), dash * 2):
        draw.line((x, y0, min(x + dash, x1), y0), fill=color, width=width)
        draw.line((x, y1, min(x + dash, x1), y1), fill=color, width=width)
    for y in range(int(y0), int(y1), dash * 2):
        draw.line((x0, y, x0, min(y + dash, y1)), fill=color, width=width)
        draw.line((x1, y, x1, min(y + dash, y1)), fill=color, width=width)


def _diamond(draw, cx, cy, r, color):
    draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=color)


def _title(draw, block, scale, theme, look, symmetric):
    paper, foil, ink = theme
    x, y, w, h = (v * scale for v in (block.x, block.y, block.w, block.h))
    title_size = int(min(h * 0.36, w / max(4, len(block.text)) * 1.7))
    italic = look == "candid"
    title_font = _font("CormorantGaramond-Italic.ttf" if italic else "CormorantGaramond.ttf", title_size, "Medium" if not italic else "Regular")
    sub_font = _font("CormorantSC-Medium.ttf", max(6, int(title_size * 0.26)))
    tracking = max(1, int(sub_font.size * 0.22))
    tw = draw.textlength(block.text, font=title_font)
    sw = _spaced_len(draw, block.sub.upper(), sub_font, tracking)
    center = block.align == "center"
    ty = y + h * 0.18
    tx = x + (w - tw) / 2 if center else x
    draw.text((tx, ty), block.text, font=title_font, fill=ink)
    rule_y = ty + title_size * 1.18
    if center:
        half = min(w * 0.22, tw * 0.6)
        mid = x + w / 2
        draw.line((mid - half, rule_y, mid - title_size * 0.18, rule_y), fill=foil, width=max(1, int(scale * 6)))
        draw.line((mid + title_size * 0.18, rule_y, mid + half, rule_y), fill=foil, width=max(1, int(scale * 6)))
        _diamond(draw, mid, rule_y, max(2, title_size * 0.07), foil)
        _spaced(draw, (x + (w - sw) / 2, rule_y + title_size * 0.22), block.sub.upper(), sub_font, _mix(ink, paper, 0.25), tracking)
    else:
        draw.line((tx, rule_y, tx + min(w * 0.18, title_size * 1.4), rule_y), fill=foil, width=max(1, int(scale * 5)))
        _spaced(draw, (tx, rule_y + title_size * 0.22), block.sub.upper(), sub_font, _mix(ink, paper, 0.3), tracking)


def render_page(page: Page, long_side: int = 2400, label: bool = False) -> Image.Image:
    spread = page.spread
    style = getattr(spread, "style", {"frame": False, "symmetric": False})
    theme = EVENT_THEME[spread.event]
    paper, foil, ink = theme
    if spread.look == "candid":
        paper = _mix(paper, (252, 251, 249), 0.55)
    scale = long_side / max(spread.width, spread.height)
    width, height = int(round(spread.width * scale)), int(round(spread.height * scale))
    canvas = _paper(width, height, paper, spread.look != "candid").copy()
    draw = ImageDraw.Draw(canvas)
    landscape = spread.width >= spread.height
    # Page ornament for formal spreads: a double foil rule inside each page edge.
    if style.get("frame"):
        inset = int(min(width, height) * 0.03)
        pages = ((0, 0, width // 2, height), (width // 2, 0, width, height)) if landscape else ((0, 0, width, height // 2), (0, height // 2, width, height))
        for x0, y0, x1, y1 in pages:
            draw.rectangle((x0 + inset, y0 + inset, x1 - inset, y1 - inset), outline=_mix(foil, paper, 0.35), width=max(1, int(scale * 5)))
            draw.rectangle((x0 + inset * 1.35, y0 + inset * 1.35, x1 - inset * 1.35, y1 - inset * 1.35), outline=_mix(foil, paper, 0.6), width=1)
    for slot, placed in zip(spread.slots, page.placed):
        x0, y0 = slot.x * scale, slot.y * scale
        w, h = max(1, int(round(slot.w * scale))), max(1, int(round(slot.h * scale)))
        if placed is not None:
            cx, cy, cw, ch = placed.crop
            photo = _source(placed.file).crop((cx, cy, cx + cw, cy + ch)).resize((w, h), Image.Resampling.LANCZOS)
            if style.get("frame"):
                pad = max(2, int(scale * 22))
                draw.rectangle((x0 - pad, y0 - pad, x0 + w + pad - 1, y0 + h + pad - 1), outline=foil, width=max(1, int(scale * 6)))
            canvas.paste(photo, (int(round(x0)), int(round(y0))))
        else:
            shade = _mix(paper, ink, 0.07)
            draw.rectangle((x0, y0, x0 + w, y0 + h), fill=shade)
            _dashed(draw, (x0 + 2, y0 + 2, x0 + w - 2, y0 + h - 2), _mix(ink, paper, 0.45), max(1, int(scale * 4)), max(3, int(long_side / 160)))
    if page.review is not None:
        font = _font("CormorantSC-Medium.ttf", max(7, int(height * 0.035)))
        text = "Manual review · photographs needed"
        tw = draw.textlength(text, font=font)
        draw.rectangle(((width - tw) / 2 - 12, height * 0.46 - 6, (width + tw) / 2 + 12, height * 0.46 + font.size + 8), fill=_mix(paper, (255, 255, 255), 0.6), outline=foil)
        draw.text(((width - tw) / 2, height * 0.46), text, font=font, fill=ink)
    for block in getattr(spread, "texts", ()):
        _title(draw, block, scale, (paper, foil, ink), spread.look, style.get("symmetric"))
    # Fold shadow: darken what is there, never paint a light seam.
    shade = Image.new("L", (width, height), 0)
    sd = ImageDraw.Draw(shade)
    band = max(3, int((width if landscape else height) * 0.012))
    mid = (width if landscape else height) // 2
    for i in range(band):
        alpha = int(46 * (1 - i / band) ** 2)
        if landscape:
            sd.line((mid + i, 0, mid + i, height), fill=alpha)
            sd.line((mid - i - 1, 0, mid - i - 1, height), fill=int(alpha * 0.6))
        else:
            sd.line((0, mid + i, width, mid + i), fill=alpha)
            sd.line((0, mid - i - 1, width, mid - i - 1), fill=int(alpha * 0.6))
    canvas.paste(Image.new("RGB", (width, height), (0, 0, 0)), (0, 0), shade)
    draw = ImageDraw.Draw(canvas)
    # Folios
    folio = _font("CormorantSC-Medium.ttf", max(6, int(min(width, height) * 0.022)))
    left_no, right_no = f"{spread.index * 2:02d}", f"{spread.index * 2 + 1:02d}"
    my = height - min(width, height) * 0.045
    if landscape:
        draw.text((min(width, height) * 0.05, my), left_no, font=folio, fill=_mix(ink, paper, 0.4))
        draw.text((width - min(width, height) * 0.05 - draw.textlength(right_no, font=folio), my), right_no, font=folio, fill=_mix(ink, paper, 0.4))
    if label:
        small = _font("CormorantSC-Medium.ttf", max(7, int(height * 0.06)))
        tag = f"{spread.index} · {spread.chapter.replace('_', ' ')}"
        draw.rectangle((0, 0, draw.textlength(tag, font=small) + 10, small.size + 6), fill=(20, 18, 16))
        draw.text((5, 2), tag, font=small, fill=(240, 236, 228))
    return canvas
