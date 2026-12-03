"""Designed title card, end card and chapter lower-thirds.

Typography: Instrument Serif for the event line, Bricolage Grotesque for small
tracked labels. Colours follow the product palette: paper text, turmeric accent
rule. Every element fades in while rising a little, one after another, over a
slow, blurred, darkened piece of the event's own footage.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
SERIF = FONTS / "InstrumentSerif-Regular.ttf"
SERIF_ITALIC = FONTS / "InstrumentSerif-Italic.ttf"
GROTESK = FONTS / "BricolageGrotesque-Variable.ttf"

PAPER = (243, 238, 230)
TURMERIC = (246, 185, 59)
INK = (20, 17, 15)
FPS = 30
MATTE_BLACK = 0.12

EVENT_WORDS = {
    "wedding": "Wedding",
    "reception": "Reception",
    "engagement": "Engagement",
    "baby_shower": "Baby Shower",
    "valaikappu": "Valaikappu",
    "birthday": "Birthday",
    "corporate": "Celebration",
    "maternity": "Maternity Story",
    "retirement": "Retirement",
    "upanayanam": "Upanayanam",
    "housewarming": "Housewarming",
    "anniversary": "Anniversary",
    "annaprasanam": "Annaprasanam",
}

KICKERS = {
    "wedding": "Two families, one celebration",
    "reception": "An evening to remember",
    "engagement": "The promise begins",
    "baby_shower": "Waiting with love",
    "valaikappu": "Bangles, blessings and love",
    "birthday": "Together we celebrate",
    "corporate": "Together we celebrate",
    "maternity": "Waiting with love",
    "retirement": "With gratitude",
    "upanayanam": "A sacred beginning",
    "housewarming": "A new home, blessed",
    "anniversary": "Years of togetherness",
    "annaprasanam": "The first grain",
}


def event_line(event: str, honoree: str = "", title: str = "") -> tuple[str, str]:
    """Return (lead, word): e.g. ("Asha’s", "Birthday"). Never the bare event word alone."""
    if title.strip():
        parts = title.strip().rsplit(" ", 1)
        return (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])
    word = EVENT_WORDS.get(event, event.replace("_", " ").title())
    if honoree.strip():
        name = honoree.strip()
        return (f"{name}’" if name.endswith("s") else f"{name}’s", word)
    return ("A", f"{word} to Remember") if len(word) < 12 else ("The", word)


def _font(path: Path, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(path), max(8, int(size)))
    if weight is not None:
        try:
            font.set_variation_by_axes([min(96, max(12, size)), weight, 100])
        except Exception:  # pragma: no cover - fonts without axes
            pass
    return font


def _tracked(text: str, font: ImageFont.FreeTypeFont, tracking: float) -> tuple[int, int, list[tuple[str, int]]]:
    """Lay out characters with extra spacing (tracking in em)."""
    gap = font.size * tracking
    x = 0.0
    placed = []
    for char in text:
        placed.append((char, int(round(x))))
        x += font.getlength(char) + gap
    width = int(round(x - gap)) if text else 0
    ascent, descent = font.getmetrics()
    return width, ascent + descent, placed


@dataclass
class Layer:
    image: np.ndarray  # premultiplied float RGBA, HxWx4, 0..1
    x: int
    y: int
    delay: float
    rise: float
    duration: float = 1.0
    wipe: bool = False  # draw from the centre outwards (accent rule)


def _layer_from_pil(image: Image.Image, x: int, y: int, delay: float, rise: float, shadow: int = 0, wipe: bool = False) -> Layer:
    if shadow:
        pad = shadow * 3
        canvas = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad), (0, 0, 0, 0))
        alpha = Image.new("L", canvas.size, 0)
        alpha.paste(image.getchannel("A"), (pad, pad + shadow // 3))
        alpha = alpha.filter(ImageFilter.GaussianBlur(shadow)).point(lambda v: int(v * 0.55))
        shade = Image.new("RGBA", canvas.size, INK + (0,))
        shade.putalpha(alpha)
        canvas = Image.alpha_composite(canvas, shade)
        canvas.alpha_composite(image, (pad, pad))
        image, x, y = canvas, x - pad, y - pad
    array = np.asarray(image, dtype=np.float32) / 255.0
    array[..., :3] *= array[..., 3:4]
    return Layer(array, x, y, delay, rise, wipe=wipe)


def _text_image(text: str, font: ImageFont.FreeTypeFont, color: tuple, tracking: float = 0.0, opacity: float = 1.0) -> Image.Image:
    width, height, placed = _tracked(text, font, tracking)
    left = -min(0, font.getbbox(text[:1] or " ")[0]) if text else 0
    image = Image.new("RGBA", (width + left + font.size // 4, height + font.size // 6), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    fill = color + (int(255 * opacity),)
    for char, x in placed:
        draw.text((x + left, 0), char, font=font, fill=fill)
    return image


def _rule(width: int, thickness: int) -> Image.Image:
    """Turmeric hairline with a small diamond in the middle, softly fading at both ends."""
    height = thickness * 7
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    mid = height // 2
    draw.rectangle([0, mid - thickness // 2, width, mid + (thickness - thickness // 2) - 1], fill=TURMERIC + (255,))
    d = thickness * 3
    cx = width // 2
    draw.polygon([(cx, mid - d), (cx + d, mid), (cx, mid + d), (cx - d, mid)], fill=TURMERIC + (255,))
    draw.polygon([(cx, mid - d + thickness * 2), (cx + d - thickness * 2, mid), (cx, mid + d - thickness * 2), (cx - d + thickness * 2, mid)], fill=INK + (0,))
    ramp = np.ones(width, np.float32)
    edge = max(1, width // 5)
    ramp[:edge] = np.linspace(0, 1, edge)
    ramp[-edge:] = np.linspace(1, 0, edge)
    alpha = np.asarray(image.getchannel("A"), np.float32) * ramp[None, :]
    image.putalpha(Image.fromarray(alpha.astype(np.uint8)))
    return image


def _fit(path: Path, text: str, size: int, max_width: int, minimum: int) -> ImageFont.FreeTypeFont:
    font = _font(path, size)
    while font.getlength(text) > max_width and font.size > minimum:
        font = _font(path, int(font.size * 0.96))
    return font


def title_layers(size: tuple[int, int], *, kicker: str, lead: str, word: str, names: str, details: str) -> tuple[list[Layer], dict]:
    width, height = size
    portrait = height > width
    safe = int(width * (0.1 if portrait else 0.12))
    max_width = width - 2 * safe
    layers: list[Layer] = []
    blocks: list[tuple[Image.Image, float, float, int, bool]] = []  # image, delay, rise, gap_after, wipe

    small = int(height * (0.02 if not portrait else 0.0135))
    kicker_font = _font(GROTESK, small, weight=560)
    blocks.append((_text_image(kicker.upper(), kicker_font, TURMERIC, tracking=0.34), 0.25, 0.022, int(height * 0.028), False))

    title_size = int(height * (0.168 if not portrait else 0.128))
    serif = _font(SERIF, title_size)
    minimum = int(height * 0.07 / 0.73) + 1  # cap height never below 7% of the frame height
    metrics = {"title_font_px": [], "title_cap_px": [], "title_cap_fraction": []}
    italic = _font(SERIF_ITALIC, title_size)
    single = serif.getlength(f"{lead} ") + italic.getlength(word) if lead else italic.getlength(word)
    if not portrait and single <= max_width:
        rows = [[(f"{lead} " if lead else "", SERIF), (word, SERIF_ITALIC)]]
    else:
        rows = ([[(lead, SERIF)]] if lead else []) + [[(word, SERIF_ITALIC)]]
    for number, row in enumerate(rows):
        size_now = title_size
        while True:
            fonts = [_font(path, size_now) for _text, path in row]
            span = sum(font.getlength(text) for (text, _p), font in zip(row, fonts))
            if span <= max_width or size_now <= minimum:
                break
            size_now = int(size_now * 0.96)
        pieces = [_text_image(text, font, PAPER) for (text, _p), font in zip(row, fonts) if text]
        image = Image.new("RGBA", (sum(int(font.getlength(text)) for (text, _p), font in zip(row, fonts)) + size_now // 3, max(p.height for p in pieces)), (0, 0, 0, 0))
        x = 0
        for (text, _p), font in zip(row, fonts):
            if not text:
                continue
            image.alpha_composite(_text_image(text, font, PAPER), (x, 0))
            x += int(font.getlength(text))
        font = fonts[-1]
        cap = font.getbbox("H")[3] - font.getbbox("H")[1]
        metrics["title_font_px"].append(font.size)
        metrics["title_cap_px"].append(cap)
        metrics["title_cap_fraction"].append(round(cap / height, 4))
        bbox = image.getbbox()
        image = image.crop((bbox[0], max(0, bbox[1] - font.size // 12), bbox[2], min(image.height, bbox[3] + font.size // 12)))
        gap = int(height * (0.012 if number < len(rows) - 1 else 0.034))
        blocks.append((image, 0.5 + 0.18 * number, 0.03, gap, False))

    rule_width = int(min(max_width * 0.42, width * 0.26))
    blocks.append((_rule(rule_width, max(2, height // 300)), 1.0, 0.0, int(height * 0.032), True))

    if names:
        names_font = _fit(SERIF_ITALIC, names, int(height * (0.054 if not portrait else 0.04)), max_width, int(height * 0.025))
        blocks.append((_text_image(names, names_font, PAPER), 1.2, 0.02, int(height * 0.022), False))
    if details:
        details_font = _font(GROTESK, int(height * (0.021 if not portrait else 0.0145)), weight=480)
        text = details.upper()
        image = _text_image(text, details_font, PAPER, tracking=0.26, opacity=0.82)
        while image.width > max_width and details_font.size > 10:
            details_font = _font(GROTESK, int(details_font.size * 0.95), weight=480)
            image = _text_image(text, details_font, PAPER, tracking=0.26, opacity=0.82)
        blocks.append((image, 1.42, 0.018, 0, False))

    total = sum(image.height + gap for image, _d, _r, gap, _w in blocks)
    y = (height - total) // 2 - int(height * 0.01)
    for image, delay, rise, gap, wipe in blocks:
        x = (width - image.width) // 2
        layers.append(_layer_from_pil(image, x, y, delay, rise * height, shadow=max(2, height // 220), wipe=wipe))
        y += image.height + gap
    return layers, metrics


def end_layers(size: tuple[int, int], *, names: str, details: str) -> tuple[list[Layer], dict]:
    width, height = size
    portrait = height > width
    safe = int(width * (0.1 if portrait else 0.12))
    max_width = width - 2 * safe
    blocks = []
    font = _fit(SERIF_ITALIC, "Thank you", int(height * (0.19 if not portrait else 0.12)), max_width, int(height * 0.07 / 0.73) + 1)
    image = _text_image("Thank you", font, PAPER)
    bbox = image.getbbox()
    image = image.crop((0, max(0, bbox[1] - font.size // 12), image.width, min(image.height, bbox[3] + font.size // 10)))
    cap = font.getbbox("T")[3] - font.getbbox("T")[1]
    blocks.append((image, 0.2, 0.03, int(height * 0.03), False))
    blocks.append((_rule(int(min(max_width * 0.42, width * 0.22)), max(2, height // 300)), 0.7, 0.0, int(height * 0.03), True))
    if names:
        names_font = _fit(SERIF, names, int(height * (0.056 if not portrait else 0.04)), max_width, int(height * 0.025))
        blocks.append((_text_image(names, names_font, PAPER), 0.9, 0.02, int(height * 0.02), False))
    if details:
        details_font = _font(GROTESK, int(height * (0.0185 if not portrait else 0.0145)), weight=480)
        blocks.append((_text_image(details.upper(), details_font, PAPER, tracking=0.26, opacity=0.82), 1.1, 0.018, 0, False))
    total = sum(image.height + gap for image, _d, _r, gap, _w in blocks)
    y = (height - total) // 2
    layers = []
    for image, delay, rise, gap, wipe in blocks:
        layers.append(_layer_from_pil(image, (width - image.width) // 2, y, delay, rise * height, shadow=max(2, height // 220), wipe=wipe))
        y += image.height + gap
    return layers, {"thank_you_font_px": font.size, "thank_you_cap_px": cap, "thank_you_cap_fraction": round(cap / height, 4)}


def _ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return 1 - (1 - value) ** 3


def _composite(frame: np.ndarray, layer: Layer, t: float, exit_at: float | None) -> None:
    progress = _ease((t - layer.delay) / layer.duration)
    if progress <= 0:
        return
    opacity = progress
    offset = layer.rise * (1 - progress)
    if exit_at is not None and t > exit_at:
        out = _ease((t - exit_at) / 0.8)
        opacity *= 1 - out
        offset -= layer.rise * 0.8 * out
    if opacity <= 0.001:
        return
    image = layer.image
    if layer.wipe:
        cols = image.shape[1]
        keep = int(cols * progress / 2)
        image = image.copy()
        image[:, : max(0, cols // 2 - keep)] = 0
        image[:, cols // 2 + keep :] = 0
    y = int(round(layer.y + offset))
    x = layer.x
    h, w = image.shape[:2]
    fy0, fx0 = max(0, y), max(0, x)
    fy1, fx1 = min(frame.shape[0], y + h), min(frame.shape[1], x + w)
    if fy1 <= fy0 or fx1 <= fx0:
        return
    part = image[fy0 - y : fy1 - y, fx0 - x : fx1 - x] * opacity
    region = frame[fy0:fy1, fx0:fx1].astype(np.float32) / 255.0
    region = region * (1 - part[..., 3:4]) + part[..., :3]
    frame[fy0:fy1, fx0:fx1] = (np.clip(region, 0, 1) * 255 + 0.5).astype(np.uint8)


def _background(frame: np.ndarray, vignette: np.ndarray) -> np.ndarray:
    base = frame.astype(np.float32) / 255.0
    base = base * np.array([1.05, 0.98, 0.9], np.float32)  # warm (RGB)
    ink = np.array(INK, np.float32) / 255.0
    base = base * (1 - vignette) + ink * vignette
    lift = np.array([0.145, 0.118, 0.095], np.float32)  # warm lifted black, never a dead flat black
    return np.clip(lift + (1 - lift) * base, 0, 1)


def _vignette(size: tuple[int, int]) -> np.ndarray:
    width, height = size
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx = (xx - width / 2) / (width / 2)
    dy = (yy - height / 2) / (height / 2)
    radius = np.sqrt(dx**2 * 0.8 + dy**2 * 0.9)
    return (0.5 + 0.38 * np.clip(radius, 0, 1.4) ** 1.6 / 1.4**1.6)[..., None].astype(np.float32)


def render_card(
    output: Path,
    background: tuple[Path, float, float, str],
    size: tuple[int, int],
    layers: list[Layer],
    seconds: float,
    *,
    exit_at: float | None = None,
) -> Path:
    """background = (source, start, available_seconds, crop_filter). The footage is slowed, blurred and darkened."""
    width, height = size
    source, start, available, crop = background
    slow = max(1.0, seconds / max(0.5, available))
    scale = 1.08
    # The background is blurred anyway, so it is read at a quarter of the size and enlarged.
    bw, bh = int(width * scale / 4) // 2 * 2, int(height * scale / 4) // 2 * 2
    sigma = max(3, width // 240)
    vf = (
        f"{crop}scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
        f"setpts={slow:.4f}*(PTS-STARTPTS),fps={FPS},gblur=sigma={sigma},eq=saturation=0.8:contrast=0.95"
    )
    reader = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{available:.3f}", "-i", str(source),
         "-vf", vf, "-frames:v", str(int(seconds * FPS) + 2), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
    )
    writer = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-",
         "-f", "lavfi", "-t", f"{seconds:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
         "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
         "-map_metadata", "-1", str(output)],
        stdin=subprocess.PIPE,
    )
    small_w, small_h = width // 4, height // 4
    vignette = _vignette((small_w, small_h))
    frame_bytes = bw * bh * 3
    last = None
    total = int(round(seconds * FPS))
    for index in range(total):
        chunk = reader.stdout.read(frame_bytes)
        if len(chunk) == frame_bytes:
            last = np.frombuffer(chunk, np.uint8).reshape(bh, bw, 3)
        if last is None:
            last = np.full((bh, bw, 3), 40, np.uint8)
        t = index / FPS
        grow = 1.0 + (scale - 1.0) * _ease(t / max(seconds, 0.1))  # slow pull-back
        cw, ch = min(bw, int(small_w * grow)), min(bh, int(small_h * grow))
        x0, y0 = (bw - cw) // 2, (bh - ch) // 2
        view = cv2.resize(last[y0 : y0 + ch, x0 : x0 + cw], (small_w, small_h), interpolation=cv2.INTER_AREA)
        shade = (_background(view, vignette) * 255).astype(np.uint8)
        frame = cv2.resize(shade, (width, height), interpolation=cv2.INTER_CUBIC)
        for layer in layers:
            _composite(frame, layer, t, exit_at)
        writer.stdin.write(frame.tobytes())
    writer.stdin.close()
    writer.wait()
    reader.stdout.close()
    reader.wait()
    if writer.returncode != 0:
        raise RuntimeError(f"card render failed for {output.name}")
    return output


def lower_third(path: Path, size: tuple[int, int], text: str, kicker: str = "") -> Path:
    """Full-frame transparent PNG: chapter name bottom-left inside the safe area."""
    width, height = size
    portrait = height > width
    margin_x = int(width * (0.08 if portrait else 0.065))
    margin_y = int(height * (0.11 if portrait else 0.09))
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    scrim_h = int(height * 0.32)
    ramp = (np.linspace(0, 1, scrim_h) ** 1.8 * 115).astype(np.uint8)
    scrim = Image.new("RGBA", (width, scrim_h), INK + (0,))
    scrim.putalpha(Image.fromarray(np.repeat(ramp[:, None], width, axis=1)))
    canvas.alpha_composite(scrim, (0, height - scrim_h))
    title_font = _fit(SERIF_ITALIC, text, int(height * (0.06 if not portrait else 0.042)), width - 2 * margin_x, int(height * 0.03))
    title = _text_image(text, title_font, PAPER)
    bbox = title.getbbox()
    title = title.crop((0, bbox[1], title.width, bbox[3] + 4))
    y = height - margin_y - title.height
    canvas.alpha_composite(title, (margin_x, y))
    rule_y = y - int(height * 0.022)
    ImageDraw.Draw(canvas).rectangle([margin_x, rule_y, margin_x + int(width * 0.05), rule_y + max(2, height // 450)], fill=TURMERIC + (255,))
    if kicker:
        kicker_font = _font(GROTESK, int(height * (0.016 if not portrait else 0.012)), weight=560)
        label = _text_image(kicker.upper(), kicker_font, TURMERIC, tracking=0.3)
        canvas.alpha_composite(label, (margin_x, rule_y - int(height * 0.012) - label.height))
    canvas.save(path)
    return path
