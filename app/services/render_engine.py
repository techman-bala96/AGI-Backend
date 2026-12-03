"""One renderer for preview and full export.

`apply_ops` is the only pixel path. Preview calls it after scaling the source.
Full export calls it on the original pixels. The original array is not written.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image, ImageFilter


PHOTO_OPS = {
    "transform",
    "crop",
    "exposure",
    "contrast",
    "highlights",
    "shadows",
    "white_balance",
    "saturation",
    "vibrance",
    "curves",
    "levels",
    "hsl",
    "black_and_white",
    "tint",
    "sharpen",
    "denoise",
    "vignette",
    "blur",
    "heal",
    "clone",
    "spot",
}
SLOT_OPS = {"shape", "radius", "border", "shadow", "opacity", "blend"}
BACKGROUND_OPS = {"color", "gradient", "texture", "image", "blur", "opacity"}


def apply_ops(image: Image.Image, ops: list[dict], *, target: str = "full") -> tuple[Image.Image, list[str]]:
    source = image.copy()
    # Ops run on the original pixels for both targets. Preview is that result
    # scaled down, so blur and sharpen match the print file.
    working = image.copy()
    problems: list[str] = []
    page = Image.new("RGB", working.size, (255, 255, 255))
    photo = working.convert("RGB")
    for op in ops or []:
        name = str(op.get("op") or "")
        scope = str(op.get("scope") or "")
        params = op.get("params") or {}
        known = {"photo": PHOTO_OPS, "slot": SLOT_OPS, "background": BACKGROUND_OPS}.get(scope)
        if known is None or name not in known:
            problems.append(f"Op '{name}' on {scope or 'missing scope'} is not in the schema.")
            continue
        if scope == "photo":
            photo, note = _photo(photo, name, params)
        elif scope == "background":
            page, note = _background(page, name, params)
        else:
            photo, note = _slot(photo, name, params)
        if note:
            problems.append(note)
    page.paste(photo, (0, 0))
    if image.tobytes() != source.tobytes():
        problems.append("The renderer wrote on the original image.")
    if target == "preview":
        page.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    return page, problems


def _photo(image: Image.Image, name: str, params: dict) -> tuple[Image.Image, str | None]:
    array = np.asarray(image).astype(np.float32)
    note = None
    if name == "transform":
        image = image.rotate(float(params.get("rotate") or 0), expand=True, fillcolor=(255, 255, 255))
        flip = params.get("flip") or "none"
        if flip == "horizontal":
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        elif flip == "vertical":
            image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        return image, None
    if name == "crop":
        x, y = int(params.get("x") or 0), int(params.get("y") or 0)
        w, h = int(params.get("w") or 0), int(params.get("h") or 0)
        if w < 1 or h < 1 or x < 0 or y < 0 or x + w > image.width or y + h > image.height:
            return image, "Crop sits outside the photograph and was not applied."
        return image.crop((x, y, x + w, y + h)), None
    if name == "exposure":
        stops = _clamp(float(params.get("stops") or 0), -3, 3)
        array *= 2**stops
    elif name == "contrast":
        amount = _clamp(float(params.get("amount") or 0), -1, 1)
        array = (array - 128) * (1 + amount) + 128
    elif name == "highlights":
        amount = _clamp(float(params.get("amount") or 0), -1, 1)
        weight = np.clip((array - 128) / 128, 0, 1)
        array += weight * amount * 80
    elif name == "shadows":
        amount = _clamp(float(params.get("amount") or 0), -1, 1)
        weight = np.clip((128 - array) / 128, 0, 1)
        array += weight * amount * 80
    elif name == "white_balance":
        temperature = _clamp(float(params.get("temperature") or 0), -1, 1)
        array[..., 0] *= 1 + temperature * 0.25
        array[..., 2] *= 1 - temperature * 0.25
    elif name == "saturation":
        amount = _clamp(float(params.get("amount") or 0), -1, 1)
        grey = array.mean(axis=2, keepdims=True)
        array = grey + (array - grey) * (1 + amount)
    elif name == "vibrance":
        amount = _clamp(float(params.get("amount") or 0), -1, 1)
        grey = array.mean(axis=2, keepdims=True)
        spread = np.abs(array - grey).mean(axis=2, keepdims=True) / 128
        array = grey + (array - grey) * (1 + amount * (1 - spread))
    elif name == "black_and_white":
        grey = array[..., 0] * 0.2126 + array[..., 1] * 0.7152 + array[..., 2] * 0.0722
        if params.get("style") == "matte":
            grey = grey * 0.85 + 24
        array = np.stack([grey, grey, grey], axis=2)
    elif name == "tint":
        grey = array[..., 0] * 0.2126 + array[..., 1] * 0.7152 + array[..., 2] * 0.0722
        rgb = params.get("rgb") or [112, 66, 20]
        tone = np.array(rgb, dtype=np.float32) / 255
        array = (grey[..., None] / 255) * tone * 255
    elif name == "levels":
        black = _clamp(float(params.get("black") or 0), 0, 1)
        white = _clamp(float(params.get("white") or 1), 0, 1)
        if white <= black:
            return image, "Levels white point is not above the black point."
        gamma = _clamp(float(params.get("gamma") or 1), 0.1, 3)
        array = np.clip((array / 255 - black) / (white - black), 0, 1) ** (1 / gamma) * 255
    elif name == "curves":
        points = params.get("points") or [{"x": 0, "y": 0}, {"x": 1, "y": 1}]
        xs = [float(point["x"]) for point in points]
        ys = [float(point["y"]) for point in points]
        lookup = np.interp(np.arange(256) / 255, xs, ys) * 255
        array = lookup[np.clip(array, 0, 255).astype(np.uint8)]
    elif name == "hsl":
        array = _hsl(array, float(params.get("hue") or 0), float(params.get("saturation") or 0), float(params.get("lightness") or 0))
    elif name == "sharpen":
        amount = _clamp(float(params.get("amount") or 0), 0, 2)
        radius = _clamp(float(params.get("radius") or 1), 0.5, 5)
        blurred = image.filter(ImageFilter.GaussianBlur(radius))
        array = array + (array - np.asarray(blurred).astype(np.float32)) * amount
    elif name == "denoise":
        radius = _clamp(float(params.get("radius") or 0), 0, 3)
        return image.filter(ImageFilter.MedianFilter(max(1, int(radius) * 2 + 1))), None
    elif name == "blur":
        radius = _clamp(float(params.get("radius") or 0), 0, 20)
        return image.filter(ImageFilter.GaussianBlur(radius)), None
    elif name == "vignette":
        amount = _clamp(float(params.get("amount") or 0), 0, 1)
        height, width = array.shape[:2]
        yy, xx = np.mgrid[0:height, 0:width]
        dx = (xx - width / 2) / (width / 2)
        dy = (yy - height / 2) / (height / 2)
        mask = np.clip(1 - amount * (dx**2 + dy**2), 0, 1)
        array *= mask[..., None]
    elif name in {"heal", "clone", "spot"}:
        return _patch(image, name, params)
    else:
        return image, f"Op '{name}' on photo is not in the schema."
    return Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), "RGB"), note


def _slot(image: Image.Image, name: str, params: dict) -> tuple[Image.Image, str | None]:
    if name == "opacity":
        amount = _clamp(float(params.get("amount") if params.get("amount") is not None else 1), 0, 1)
        rgba = image.convert("RGBA")
        alpha = np.asarray(rgba).astype(np.float32)
        alpha[..., 3] *= amount
        return Image.fromarray(np.clip(alpha, 0, 255).astype(np.uint8), "RGBA"), None
    if name == "border":
        px = max(0, int(params.get("px") or 0))
        rgb = tuple(int(channel) for channel in (params.get("rgb") or [0, 0, 0]))
        draw = image.copy()
        pixels = draw.load()
        width, height = draw.size
        for x in range(width):
            for y in range(min(px, height)):
                pixels[x, y] = rgb
                pixels[x, height - 1 - y] = rgb
        for y in range(height):
            for x in range(min(px, width)):
                pixels[x, y] = rgb
                pixels[width - 1 - x, y] = rgb
        return draw, None
    if name in {"shape", "radius", "shadow", "blend"}:
        return image, f"Op '{name}' is in the schema and was kept, but this build does not change pixels for it yet."
    return image, f"Op '{name}' on slot is not in the schema."


def _background(image: Image.Image, name: str, params: dict) -> tuple[Image.Image, str | None]:
    if name == "color":
        rgb = tuple(int(channel) for channel in (params.get("rgb") or [255, 255, 255]))
        return Image.new("RGB", image.size, rgb), None
    if name == "gradient":
        start = np.array(params.get("start") or [255, 255, 255], dtype=np.float32)
        end = np.array(params.get("end") or [0, 0, 0], dtype=np.float32)
        width, height = image.size
        ramp = np.linspace(0, 1, width, dtype=np.float32)
        row = start + (end - start) * ramp[:, None]
        array = np.broadcast_to(row, (height, width, 3)).copy()
        return Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), "RGB"), None
    if name == "image":
        return image, "Background image is named but no pixels were supplied."
    if name == "texture":
        if params.get("kind") == "paper":
            rng = np.random.default_rng(1)
            noise = rng.integers(0, 12, size=(image.height, image.width, 1), dtype=np.int16)
            array = np.clip(np.asarray(image).astype(np.int16) + noise, 0, 255).astype(np.uint8)
            return Image.fromarray(array, "RGB"), None
        return image, None
    if name == "blur":
        return image.filter(ImageFilter.GaussianBlur(_clamp(float(params.get("radius") or 0), 0, 20))), None
    if name == "opacity":
        amount = _clamp(float(params.get("amount") if params.get("amount") is not None else 1), 0, 1)
        white = Image.new("RGB", image.size, (255, 255, 255))
        return Image.blend(white, image.convert("RGB"), amount), None
    return image, f"Op '{name}' on background is not in the schema."


def _patch(image: Image.Image, name: str, params: dict) -> tuple[Image.Image, str | None]:
    array = np.asarray(image).copy()
    radius = max(1, int(params.get("radius") or 2))
    if name == "spot":
        at = params.get("at") or {}
        x, y = int(at.get("x") or 0), int(at.get("y") or 0)
    else:
        at = params.get("to") or {}
        src = params.get("from") or {}
        x, y = int(at.get("x") or 0), int(at.get("y") or 0)
        sx, sy = int(src.get("x") or 0), int(src.get("y") or 0)
        patch = array[max(0, sy - radius) : sy + radius, max(0, sx - radius) : sx + radius]
        if patch.size:
            array[max(0, y - radius) : y - radius + patch.shape[0], max(0, x - radius) : x - radius + patch.shape[1]] = patch
            return Image.fromarray(array, "RGB"), None
        return image, "Clone source is outside the photograph."
    ring = array[max(0, y - radius * 2) : y + radius * 2, max(0, x - radius * 2) : x + radius * 2]
    if ring.size == 0:
        return image, "Spot sits outside the photograph."
    fill = np.median(ring.reshape(-1, ring.shape[-1]), axis=0)
    array[max(0, y - radius) : y + radius, max(0, x - radius) : x + radius] = fill
    return Image.fromarray(array.astype(np.uint8), "RGB"), None


def _hsl(array: np.ndarray, hue: float, saturation: float, lightness: float) -> np.ndarray:
    rgb = np.clip(array / 255, 0, 1)
    maxc = rgb.max(axis=2)
    minc = rgb.min(axis=2)
    delta = maxc - minc
    lightness_channel = (maxc + minc) / 2
    sat = np.where(delta == 0, 0, delta / (1 - np.abs(2 * lightness_channel - 1) + 1e-6))
    hue_channel = np.zeros_like(maxc)
    mask = delta > 0
    rc, gc, bc = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    hue_channel = np.where((maxc == rc) & mask, ((gc - bc) / (delta + 1e-6)) % 6, hue_channel)
    hue_channel = np.where((maxc == gc) & mask, (bc - rc) / (delta + 1e-6) + 2, hue_channel)
    hue_channel = np.where((maxc == bc) & mask, (rc - gc) / (delta + 1e-6) + 4, hue_channel)
    hue_channel = (hue_channel * 60 + hue) % 360
    sat = np.clip(sat * (1 + saturation), 0, 1)
    lightness_channel = np.clip(lightness_channel + lightness, 0, 1)
    c = (1 - np.abs(2 * lightness_channel - 1)) * sat
    x = c * (1 - np.abs((hue_channel / 60) % 2 - 1))
    m = lightness_channel - c / 2
    h60 = hue_channel / 60
    zeros = np.zeros_like(c)
    r = np.where(h60 < 1, c, np.where(h60 < 2, x, np.where(h60 < 4, zeros, np.where(h60 < 5, x, c))))
    g = np.where(h60 < 1, x, np.where(h60 < 3, c, np.where(h60 < 4, x, zeros)))
    b = np.where(h60 < 2, zeros, np.where(h60 < 3, x, np.where(h60 < 5, c, x)))
    out = np.stack([r + m, g + m, b + m], axis=2) * 255
    return out


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
