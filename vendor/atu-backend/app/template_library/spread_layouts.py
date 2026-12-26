"""Event-specific spread geometries.

Traditional pages are symmetrical and formal. Candid pages are off-grid.
Traditional + Candid splits the sheet into a formal block and a documentary
block. Portrait pages are recomposed vertically; they are not rotated
landscape drawings. Variant 0..49 maps through a mixed radix so each of the
50 spreads in a cell changes a real ratio or a real slot count.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.template_library.print_spec import CONFIRMED_EVENTS, LOOKS, ORIENTATIONS, SIZE_ORDER, canvas_pixels


@dataclass(frozen=True)
class Frame:
    x: float
    y: float
    w: float
    h: float
    kind: str  # hero | ritual | portrait | group | candid | detail


def digits(variant: int, bases: tuple[int, ...]) -> tuple[int, ...]:
    out: list[int] = []
    value = variant
    for base in bases:
        out.append(value % base)
        value //= base
    return tuple(out)


def _bias(aspect: float) -> float:
    """Shift a primary ratio so the four trim sizes are not the same drawing."""
    if aspect >= 2.45:
        return 0.05
    if aspect >= 2.15:
        return 0.025
    if aspect >= 1.95:
        return 0.0
    if aspect >= 1.0:
        return -0.035
    if aspect >= 0.48:
        return 0.0
    if aspect >= 0.42:
        return 0.02
    return 0.045


def _extra_col(aspect: float) -> int:
    return 1 if aspect >= 2.6 else 0


def _extra_row(aspect: float) -> int:
    return 1 if aspect < 0.42 else 0


def _hsplit(
    x: float,
    y: float,
    w: float,
    h: float,
    n: int,
    gutter: float,
    kind: str,
    weights: list[float] | None = None,
) -> list[Frame]:
    n = max(1, n)
    weights = weights if weights and len(weights) == n else [1.0] * n
    gutters = gutter * (n - 1)
    usable = w - gutters
    if usable <= 0.12:
        return [Frame(x, y, w, h, kind)]
    total = sum(weights) or float(n)
    out: list[Frame] = []
    cursor = x
    for weight in weights:
        width = usable * weight / total
        out.append(Frame(cursor, y, width, h, kind))
        cursor += width + gutter
    return out


def _vsplit(
    x: float,
    y: float,
    w: float,
    h: float,
    n: int,
    gutter: float,
    kind: str,
    weights: list[float] | None = None,
) -> list[Frame]:
    n = max(1, n)
    weights = weights if weights and len(weights) == n else [1.0] * n
    gutters = gutter * (n - 1)
    usable = h - gutters
    if usable <= 0.12:
        return [Frame(x, y, w, h, kind)]
    total = sum(weights) or float(n)
    out: list[Frame] = []
    cursor = y
    for weight in weights:
        height = usable * weight / total
        out.append(Frame(x, cursor, w, height, kind))
        cursor += height + gutter
    return out


def _clamp(frames: list[Frame]) -> list[Frame]:
    cleaned: list[Frame] = []
    for frame in frames:
        x = min(max(frame.x, 0.0), 0.86)
        y = min(max(frame.y, 0.0), 0.86)
        w = min(max(frame.w, 0.12), 1.0 - x)
        h = min(max(frame.h, 0.12), 1.0 - y)
        cleaned.append(Frame(x, y, w, h, frame.kind))
    return cleaned


def _landscape_traditional(event: str, variant: int, aspect: float) -> list[Frame]:
    d0, d1, d2 = digits(variant, (5, 5, 2))
    margin = 0.03
    gutter = 0.014
    bias = _bias(aspect)
    extra = _extra_col(aspect)
    frames: list[Frame] = []

    if event == "wedding":
        hero = 0.36 + d0 * 0.035 + bias
        side = max(0.16, (1 - 2 * margin - hero - 2 * gutter) / 2)
        hero_w = 1 - 2 * margin - 2 * side - 2 * gutter
        n_side = 2 + d2
        bottom_n = 3 + d1 + extra  # 3..7, always present
        bottom_h = 0.18 + d1 * 0.012
        top_h = 1 - 2 * margin - bottom_h - gutter
        frames += _vsplit(margin, margin, side, top_h, n_side, gutter, "portrait")
        frames.append(Frame(margin + side + gutter, margin, hero_w, top_h, "hero"))
        rx = margin + side + gutter + hero_w + gutter
        frames += _vsplit(rx, margin, side, top_h, n_side, gutter, "ritual")
        frames += _hsplit(margin, margin + top_h + gutter, 1 - 2 * margin, bottom_h, bottom_n, gutter, "group")
    elif event == "reception":
        stage_h = 0.46 + d0 * 0.03 + bias * 0.5
        n_guests = 3 + d1 + extra
        frames.append(Frame(margin, margin, 1 - 2 * margin, stage_h, "hero"))
        y = margin + stage_h + gutter
        weights = [1.0 + (0.45 if i == d2 else 0.0) for i in range(n_guests)]
        frames += _hsplit(margin, y, 1 - 2 * margin, 1 - margin - y, n_guests, gutter, "group", weights)
    elif event == "engagement":
        left_w = 0.48 + d0 * 0.03 + bias
        n_right = 2 + d1 % 3 + d2
        frames.append(Frame(margin, margin, left_w, 1 - 2 * margin, "ritual"))
        x = margin + left_w + gutter
        frames += _vsplit(x, margin, 1 - margin - x, 1 - 2 * margin, n_right, gutter, "portrait")
    elif event == "baby_shower":
        right_w = 0.42 + d0 * 0.03 + bias * 0.4
        n_stack = 2 + d2
        left_w = 1 - 2 * margin - right_w - gutter
        top_share = 0.34 + d1 * 0.04
        frames.append(Frame(margin, margin, left_w, top_share, "group"))
        frames.append(Frame(margin, margin + top_share + gutter, left_w, 1 - margin - (margin + top_share + gutter), "detail"))
        if n_stack == 2:
            frames += _vsplit(margin + left_w + gutter, margin, right_w, 1 - 2 * margin, 2, gutter, "hero")
            frames[-2] = Frame(frames[-2].x, frames[-2].y, frames[-2].w, frames[-2].h, "hero")
            frames[-1] = Frame(frames[-1].x, frames[-1].y, frames[-1].w, frames[-1].h, "portrait")
        else:
            frames.append(Frame(margin + left_w + gutter, margin, right_w, 1 - 2 * margin, "hero"))
    elif event == "valaikappu":
        top_h = 0.16 + d0 * 0.02
        bot_h = 0.16 + d1 * 0.015
        mid_y = margin + top_h + gutter
        mid_h = 1 - margin - bot_h - gutter - mid_y
        frames += _hsplit(margin, margin, 1 - 2 * margin, top_h, 3 + d2 + extra, gutter, "group")
        frames.append(Frame(margin, mid_y, 1 - 2 * margin, mid_h, "ritual"))
        frames += _hsplit(margin, mid_y + mid_h + gutter, 1 - 2 * margin, bot_h, 2 + d1 % 2, gutter, "detail")
    elif event == "birthday":
        cake_h = 0.34 + d0 * 0.03
        top_h = 1 - 2 * margin - cake_h - gutter
        cols = 2 + d2 + extra
        if d1 % 2 == 0:
            frames += _hsplit(margin, margin, 1 - 2 * margin, top_h, cols + d1 % 3, gutter, "candid")
        else:
            row_h = (top_h - gutter) / 2
            frames += _hsplit(margin, margin, 1 - 2 * margin, row_h, cols, gutter, "portrait")
            frames += _hsplit(margin, margin + row_h + gutter, 1 - 2 * margin, row_h, cols, gutter, "group")
        frames.append(Frame(margin, margin + top_h + gutter, 1 - 2 * margin, cake_h, "hero"))
    elif event == "corporate":
        key_h = 0.26 + d0 * 0.025 + bias * 0.4
        team_h = 0.22 + d1 * 0.02
        y_mid = margin + key_h + gutter
        mid_h = 1 - margin - team_h - gutter - y_mid
        n_heads = 3 + d2 + d1 % 3 + extra
        frames.append(Frame(margin, margin, 1 - 2 * margin, key_h, "hero"))
        frames += _hsplit(margin, y_mid, 1 - 2 * margin, mid_h, n_heads, gutter, "portrait")
        frames.append(Frame(margin, y_mid + mid_h + gutter, 1 - 2 * margin, team_h, "group"))
    elif event == "maternity":
        left_w = 0.58 + d0 * 0.03 + bias * 0.3
        n_right = 2 + d2
        split = 0.4 + d1 * 0.04
        frames.append(Frame(margin, margin, left_w, 1 - 2 * margin, "hero"))
        x = margin + left_w + gutter
        right_w = 1 - margin - x
        frames.append(Frame(x, margin, right_w, split, "portrait" if d2 == 0 else "detail"))
        frames.append(Frame(x, margin + split + gutter, right_w, 1 - margin - (margin + split + gutter), "detail"))
        if n_right == 3:
            pass
    elif event == "retirement":
        podium = 0.34 + d0 * 0.025
        side = max(0.16, (1 - 2 * margin - podium - 2 * gutter) / 2)
        podium_w = 1 - 2 * margin - 2 * side - 2 * gutter
        n_left = 2 + d2
        n_right = 2 + (d1 % 2)
        frames += _vsplit(margin, margin, side, 1 - 2 * margin, n_left, gutter, "portrait")
        frames.append(Frame(margin + side + gutter, margin, podium_w, 1 - 2 * margin, "hero"))
        rx = margin + side + gutter + podium_w + gutter
        frames += _vsplit(rx, margin, side, 1 - 2 * margin, n_right, gutter, "group", [1.0 + d1 * 0.08, 1.0][:n_right])
    elif event == "upanayanam":
        left_w = 0.20 + d0 * 0.02
        right_w = 0.26 + d1 * 0.02 + (0.04 if extra else 0)
        mid_w = 1 - 2 * margin - left_w - right_w - 2 * gutter
        frames += _vsplit(margin, margin, left_w, 1 - 2 * margin, 2 + d2, gutter, "ritual")
        frames.append(Frame(margin + left_w + gutter, margin, mid_w, 1 - 2 * margin, "hero"))
        rx = margin + left_w + gutter + mid_w + gutter
        frames += _vsplit(rx, margin, right_w, 1 - 2 * margin, 2, gutter, "group", [1.2 + d1 * 0.05, 0.8])
    elif event == "housewarming":
        door = 0.24 + d0 * 0.02
        side = max(0.2, (1 - 2 * margin - door - 2 * gutter) / 2)
        door_w = 1 - 2 * margin - 2 * side - 2 * gutter
        n_side = 2 + d2
        top_share = 0.42 + d1 * 0.04
        frames.append(Frame(margin, margin, side, top_share, "detail"))
        frames.append(Frame(margin, margin + top_share + gutter, side, 1 - margin - (margin + top_share + gutter), "group"))
        frames.append(Frame(margin + side + gutter, margin, door_w, 1 - 2 * margin, "hero"))
        rx = margin + side + gutter + door_w + gutter
        frames += _vsplit(rx, margin, side, 1 - 2 * margin, n_side, gutter, "portrait")
    elif event == "anniversary":
        top_h = 0.58 + d0 * 0.025 + bias * 0.3
        gap = gutter + d2 * 0.02
        plate = (1 - 2 * margin - gap) / 2
        bot_n = 2 + d1 % 3 + extra
        frames.append(Frame(margin, margin, plate, top_h, "portrait"))
        frames.append(Frame(margin + plate + gap, margin, plate, top_h, "hero"))
        frames += _hsplit(margin, margin + top_h + gutter, 1 - 2 * margin, 1 - margin - (margin + top_h + gutter), bot_n, gutter, "group")
    elif event == "annaprasanam":
        plate = 0.28 + d0 * 0.025
        plate_h = 0.32 + d1 * 0.02
        arm = max(0.16, (1 - plate) / 2 - gutter)
        plate_w = 1 - 2 * arm
        top_h = max(0.16, (1 - plate_h) / 2 - gutter)
        y = top_h + gutter
        frames.append(Frame(margin, margin, 1 - 2 * margin, top_h - margin, "group"))
        frames.append(Frame(margin, y, arm - margin, plate_h, "portrait"))
        frames.append(Frame(arm, y, plate_w, plate_h, "hero"))
        frames.append(Frame(arm + plate_w + gutter, y, 1 - margin - (arm + plate_w + gutter), plate_h, "ritual"))
        bot_y = y + plate_h + gutter
        frames += _hsplit(margin, bot_y, 1 - 2 * margin, 1 - margin - bot_y, 2 + d2 + extra, gutter, "detail")
    else:
        raise KeyError(event)
    return _clamp(frames)


def _landscape_candid(event: str, variant: int, aspect: float) -> list[Frame]:
    d0, d1, d2 = digits(variant, (5, 5, 2))
    margin = 0.022
    gutter = 0.012
    bias = _bias(aspect)
    extra = _extra_col(aspect)
    frames: list[Frame] = []

    if event == "wedding":
        left_w = 0.50 + d0 * 0.03 + bias * 0.25
        n_right = 2 + d2 + (1 if d1 >= 3 else 0)
        weights = [1.0 + d1 * 0.08, 0.9, 0.75, 1.05][:n_right]
        frames.append(Frame(margin, margin, left_w, 1 - 2 * margin, "hero"))
        x = margin + left_w + gutter
        frames += _vsplit(x, margin, 1 - margin - x, 1 - 2 * margin, n_right, gutter, "candid", weights)
    elif event == "reception":
        top_h = 0.42 + d0 * 0.03
        n_bot = 3 + (d1 % 3) + extra
        offset = 0.02 + d2 * 0.03
        frames.append(Frame(margin + offset, margin, 1 - 2 * margin - offset - 0.02, top_h, "hero"))
        y = margin + top_h + gutter
        weights = [1.5 if i == d1 % n_bot else 1.0 for i in range(n_bot)]
        frames += _hsplit(margin, y, 1 - 2 * margin, 1 - margin - y, n_bot, gutter, "candid", weights)
    elif event == "engagement":
        hero_w = 0.46 + d0 * 0.03
        detail_h = 0.22 + d1 * 0.03
        frames.append(Frame(0.05, 0.06, hero_w, 0.86, "hero"))
        x = 0.08 + hero_w
        frames.append(Frame(x, 0.06, 0.92 - x, detail_h, "detail"))
        frames += _vsplit(x, 0.08 + detail_h, 0.92 - x, 0.88 - detail_h, 2 + d2, gutter, "candid")
    elif event == "baby_shower":
        right_w = 0.42 + d0 * 0.03
        share = 0.30 + d1 * 0.05
        frames.append(Frame(1 - margin - right_w, 0.04, right_w, 0.92, "hero"))
        left_w = 1 - 2 * margin - right_w - gutter
        frames.append(Frame(margin, 0.04, left_w, share, "candid"))
        frames.append(Frame(margin, 0.06 + share, left_w, 0.90 - share, "portrait" if d2 == 0 else "detail"))
    elif event == "valaikappu":
        top_h = 0.16 + d0 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, top_h, "detail"))
        y = margin + top_h + gutter
        hero_h = 0.40 + d1 * 0.02
        frames.append(Frame(0.08, y, 0.84, hero_h, "hero"))
        frames += _hsplit(margin, y + hero_h + gutter, 1 - 2 * margin, 1 - margin - (y + hero_h + gutter), 2 + d2 + extra, gutter, "candid")
    elif event == "birthday":
        cake_w = 0.48 + d0 * 0.03
        cake_h = 0.46 + d1 * 0.02
        frames.append(Frame(1 - margin - cake_w, 1 - margin - cake_h, cake_w, cake_h, "hero"))
        frames.append(Frame(margin, margin, 0.34 + d2 * 0.04, 0.34, "portrait"))
        frames.append(Frame(0.40, margin, 0.56, 0.30 + d1 * 0.01, "candid"))
        frames.append(Frame(margin, 0.40, 0.42, 0.24, "group"))
    elif event == "corporate":
        key_h = 0.22 + d0 * 0.025
        n = 4 + (d1 % 3) + extra
        frames.append(Frame(margin, margin, 1 - 2 * margin, key_h, "hero"))
        frames += _hsplit(margin, margin + key_h + gutter, 1 - 2 * margin, 0.28, n, gutter, "portrait")
        y = margin + key_h + gutter + 0.28 + gutter
        frames += _hsplit(margin, y, 1 - 2 * margin, 1 - margin - y, max(3, n - 1 - d2), gutter, "candid")
    elif event == "maternity":
        left_w = 0.66 + d0 * 0.025 + bias * 0.2
        inset_h = 0.28 + d1 * 0.03
        frames.append(Frame(margin, margin, left_w, 1 - 2 * margin, "hero"))
        frames.append(Frame(margin + left_w + gutter, 0.08, 1 - margin - (margin + left_w + gutter), inset_h, "detail"))
        if d2 == 1:
            frames.append(Frame(margin + left_w + gutter, 0.12 + inset_h, 1 - margin - (margin + left_w + gutter), 0.30, "candid"))
    elif event == "retirement":
        hero_w = 0.46 + d0 * 0.03
        hero_h = 0.55 + d1 * 0.02
        frames.append(Frame(0.06, 0.05, hero_w, hero_h, "hero"))
        frames.append(Frame(0.10 + hero_w, 0.05, 0.84 - hero_w, 0.36, "portrait"))
        n = 3 + d2 + extra
        frames += _hsplit(0.05, 0.08 + hero_h, 0.90, 0.88 - hero_h, n, gutter, "group")
    elif event == "upanayanam":
        n = 3 + d2
        weights = [0.7 + d0 * 0.08, 1.35, 0.95, 0.8][:n]
        band = 0.55 + d1 * 0.02
        frames += _hsplit(margin, margin, 1 - 2 * margin, band, n, gutter, "ritual", weights)
        frames.append(Frame(margin, margin + band + gutter, 0.46, 1 - margin - (margin + band + gutter), "hero"))
        frames.append(Frame(0.52, margin + band + gutter, 0.46, 1 - margin - (margin + band + gutter), "group"))
    elif event == "housewarming":
        door_w = 0.30 + d0 * 0.025
        n_right = 2 + d2
        weights = [1.3 + d1 * 0.06, 1.0, 0.8][:n_right]
        frames.append(Frame(margin, 0.04, door_w, 0.92, "hero"))
        frames += _vsplit(margin + door_w + gutter, 0.04, 1 - margin - (margin + door_w + gutter), 0.92, n_right, gutter, "detail", weights)
    elif event == "anniversary":
        hero_w = 0.48 + d0 * 0.025
        second_w = 0.30 + d1 * 0.015
        frames.append(Frame(0.04, 0.05, hero_w, 0.62 + d2 * 0.06, "hero"))
        frames.append(Frame(0.08 + hero_w, 0.14, second_w, 0.42, "portrait"))
        frames.append(Frame(0.08 + hero_w, 0.60, second_w, 0.32, "candid"))
    elif event == "annaprasanam":
        hero_w = 0.44 + d0 * 0.03
        hero_h = 0.50 + d1 * 0.025
        frames.append(Frame(0.04, 0.04, hero_w, hero_h, "hero"))
        frames.append(Frame(0.08 + hero_w, 0.06, 0.88 - hero_w, 0.38, "portrait"))
        frames += _hsplit(0.04, 0.08 + hero_h, 0.92, 0.88 - hero_h, 2 + d2 + extra, gutter, "group")
    else:
        raise KeyError(event)
    return _clamp(frames)


def _portrait_traditional(event: str, variant: int, aspect: float) -> list[Frame]:
    d0, d1, d2 = digits(variant, (5, 5, 2))
    margin = 0.04
    gutter = 0.016
    extra = _extra_row(aspect)
    bias = _bias(aspect)
    frames: list[Frame] = []

    if event == "wedding":
        hero_h = 0.48 + d0 * 0.03 + bias
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "hero"))
        y = margin + hero_h + gutter
        remain = 1 - margin - y
        row_h = (remain - gutter) / 2
        frames += _hsplit(margin, y, 1 - 2 * margin, row_h, 2, gutter, "ritual")
        frames += _hsplit(margin, y + row_h + gutter, 1 - 2 * margin, row_h, 2 + d2, gutter, "portrait", [1.0 + d1 * 0.06, 1.0, 0.9][: 2 + d2])
    elif event == "reception":
        hero_h = 0.36 + d0 * 0.03
        rows = 2 + d2 + extra
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "hero"))
        y = margin + hero_h + gutter
        remain = 1 - margin - y
        row_h = (remain - gutter * (rows - 1)) / rows
        for i in range(rows):
            frames.append(Frame(margin, y + i * (row_h + gutter), 1 - 2 * margin, row_h, "group" if i == d1 % rows else "portrait"))
    elif event == "engagement":
        hero_h = 0.42 + d0 * 0.028
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "ritual"))
        y = margin + hero_h + gutter
        remain = 1 - margin - y
        left = 0.42 + d1 * 0.03
        frames.append(Frame(margin, y, left, remain, "hero"))
        frames += _vsplit(margin + left + gutter, y, 1 - margin - (margin + left + gutter), remain, 2 + d2, gutter, "portrait")
    elif event == "baby_shower":
        hero_h = 0.55 + d0 * 0.025
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "hero"))
        y = margin + hero_h + gutter
        remain = 1 - margin - y
        frames += _hsplit(margin, y, 1 - 2 * margin, remain * 0.48, 2, gutter, "group")
        frames += _hsplit(margin, y + remain * 0.48 + gutter, 1 - 2 * margin, remain * 0.52 - gutter, 2 + d2, gutter, "detail", [1.0 + d1 * 0.05, 0.9, 1.1][: 2 + d2])
    elif event == "valaikappu":
        top_h = 0.16 + d0 * 0.02
        hero_h = 0.40 + d1 * 0.025
        frames += _hsplit(margin, margin, 1 - 2 * margin, top_h, 2 + d2, gutter, "group")
        y = margin + top_h + gutter
        frames.append(Frame(margin, y, 1 - 2 * margin, hero_h, "ritual"))
        y2 = y + hero_h + gutter
        frames.append(Frame(margin, y2, 1 - 2 * margin, 1 - margin - y2, "detail"))
    elif event == "birthday":
        cake_h = 0.32 + d0 * 0.03
        top = 1 - 2 * margin - cake_h - gutter
        cols = 2 + d2
        if d1 % 2 == 0:
            frames += _hsplit(margin, margin, 1 - 2 * margin, top, cols, gutter, "portrait")
        else:
            half = (top - gutter) / 2
            frames += _hsplit(margin, margin, 1 - 2 * margin, half, cols, gutter, "candid")
            frames += _hsplit(margin, margin + half + gutter, 1 - 2 * margin, half, cols, gutter, "group")
        frames.append(Frame(margin, margin + top + gutter, 1 - 2 * margin, cake_h, "hero"))
    elif event == "corporate":
        key_h = 0.24 + d0 * 0.025
        rows = 3 + extra
        frames.append(Frame(margin, margin, 1 - 2 * margin, key_h, "hero"))
        y = margin + key_h + gutter
        remain = 1 - margin - y
        row_h = (remain - gutter * (rows - 1)) / rows
        for i in range(rows):
            kind = "group" if i == rows - 1 else "portrait"
            n = 2 + (d2 if i == d1 % rows else 0)
            yy = y + i * (row_h + gutter)
            frames += _hsplit(margin, yy, 1 - 2 * margin, row_h, n, gutter, kind)
    elif event == "maternity":
        hero_h = 0.62 + d0 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "hero"))
        y = margin + hero_h + gutter
        if d2 == 0:
            frames.append(Frame(margin, y, 1 - 2 * margin, 1 - margin - y, "detail"))
        else:
            left = 0.46 + d1 * 0.03
            frames.append(Frame(margin, y, left, 1 - margin - y, "portrait"))
            frames.append(Frame(margin + left + gutter, y, 1 - margin - (margin + left + gutter), 1 - margin - y, "detail"))
    elif event == "retirement":
        hero_h = 0.46 + d0 * 0.03
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero_h, "hero"))
        y = margin + hero_h + gutter
        remain = 1 - margin - y
        left = 0.40 + d1 * 0.03
        frames.append(Frame(margin, y, left, remain, "portrait"))
        frames += _vsplit(margin + left + gutter, y, 1 - margin - (margin + left + gutter), remain, 2 + d2, gutter, "group")
    elif event == "upanayanam":
        # Ritual, boy, elders stacked — the hero is not the top band.
        top_h = 0.22 + d0 * 0.02
        hero_h = 0.34 + d1 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, top_h, "ritual"))
        y = margin + top_h + gutter
        frames.append(Frame(margin, y, 1 - 2 * margin, hero_h, "hero"))
        y2 = y + hero_h + gutter
        frames += _hsplit(margin, y2, 1 - 2 * margin, 1 - margin - y2, 2 + d2, gutter, "group")
    elif event == "housewarming":
        door_w = 0.34 + d0 * 0.03
        side = (1 - 2 * margin - door_w - 2 * gutter) / 2
        frames += _vsplit(margin, margin, side, 1 - 2 * margin, 2 + d2, gutter, "detail")
        frames.append(Frame(margin + side + gutter, margin, door_w, 1 - 2 * margin, "hero"))
        rx = margin + side + gutter + door_w + gutter
        top = 0.45 + d1 * 0.04
        frames.append(Frame(rx, margin, side, top, "group"))
        frames.append(Frame(rx, margin + top + gutter, side, 1 - margin - (margin + top + gutter), "portrait"))
    elif event == "anniversary":
        top_h = 0.36 + d0 * 0.025
        mid_h = 0.30 + d1 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, top_h, "hero"))
        y = margin + top_h + gutter
        frames.append(Frame(margin, y, 1 - 2 * margin, mid_h, "portrait"))
        y2 = y + mid_h + gutter
        frames += _hsplit(margin, y2, 1 - 2 * margin, 1 - margin - y2, 2 + d2 + extra, gutter, "group")
    elif event == "annaprasanam":
        plate_h = 0.34 + d0 * 0.025
        plate_w = 0.46 + d1 * 0.03
        frames += _hsplit(margin, margin, 1 - 2 * margin, 0.18, 2 + d2, gutter, "group")
        frames.append(Frame((1 - plate_w) / 2, 0.24, plate_w, plate_h, "hero"))
        y = 0.26 + plate_h
        frames.append(Frame(margin, y, 1 - 2 * margin, 1 - margin - y, "ritual"))
    else:
        raise KeyError(event)
    return _clamp(frames)


def _portrait_candid(event: str, variant: int, aspect: float) -> list[Frame]:
    d0, d1, d2 = digits(variant, (5, 5, 2))
    gutter = 0.014
    margin = 0.03
    extra = _extra_row(aspect)
    frames: list[Frame] = []

    if event == "wedding":
        hero_h = 0.46 + d0 * 0.03
        frames.append(Frame(0.04, 0.03, 0.62, hero_h, "hero"))
        frames += _vsplit(0.70, 0.03, 0.26, hero_h, 2, gutter, "candid", [1.0 + d1 * 0.05, 0.8])
        y = 0.06 + hero_h
        frames += _hsplit(0.04, y, 0.92, 0.94 - y, 2 + d2 + extra, gutter, "group")
    elif event == "reception":
        top = 0.34 + d0 * 0.03
        frames.append(Frame(0.05, 0.03, 0.90, top, "hero"))
        y = 0.05 + top
        n = 2 + d2 + extra
        frames += _vsplit(0.05, y, 0.90, 0.94 - y, n, gutter, "candid", [1.2 + d1 * 0.04, 0.9, 1.0, 0.8][:n])
    elif event == "engagement":
        hero_h = 0.40 + d0 * 0.03
        frames.append(Frame(0.08, 0.18, 0.84, hero_h, "hero"))
        frames.append(Frame(0.08, 0.04, 0.84, 0.12, "detail"))
        y = 0.20 + hero_h
        frames += _hsplit(0.06, y, 0.88, 0.96 - y, 2 + d2, gutter, "candid", [1.0 + d1 * 0.06, 0.85, 1.1][: 2 + d2])
    elif event == "baby_shower":
        right_w = 0.48 + d0 * 0.03
        frames.append(Frame(1 - margin - right_w, margin, right_w, 1 - 2 * margin, "hero"))
        left_w = 1 - 2 * margin - right_w - gutter
        share = 0.28 + d1 * 0.04
        frames.append(Frame(margin, margin, left_w, share, "candid"))
        frames.append(Frame(margin, margin + share + gutter, left_w, 1 - margin - (margin + share + gutter), "portrait" if d2 == 0 else "detail"))
    elif event == "valaikappu":
        top = 0.14 + d0 * 0.02
        hero = 0.42 + d1 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, top, "detail"))
        y = margin + top + gutter
        frames.append(Frame(margin, y, 1 - 2 * margin, hero, "hero"))
        y2 = y + hero + gutter
        frames += _hsplit(margin, y2, 1 - 2 * margin, 1 - margin - y2, 2 + d2, gutter, "candid")
    elif event == "birthday":
        cake = 0.30 + d0 * 0.03
        frames.append(Frame(margin, 1 - margin - cake, 1 - 2 * margin, cake, "hero"))
        top = 1 - 2 * margin - cake - gutter
        if d2 == 0:
            frames += _hsplit(margin, margin, 1 - 2 * margin, top * 0.55, 2, gutter, "portrait")
            frames.append(Frame(margin, margin + top * 0.55 + gutter, 1 - 2 * margin, top * 0.45 - gutter, "candid"))
        else:
            frames += _vsplit(margin, margin, 0.46, top, 2, gutter, "candid", [1.0 + d1 * 0.05, 0.9])
            frames.append(Frame(margin + 0.48, margin, 1 - 2 * margin - 0.48, top, "group"))
    elif event == "corporate":
        key = 0.20 + d0 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, key, "hero"))
        y = margin + key + gutter
        rows = 3 + extra
        remain = 1 - margin - y
        row_h = (remain - gutter * (rows - 1)) / rows
        for i in range(rows):
            n = 2 + (d2 if i == (d1 % rows) else 0)
            frames += _hsplit(margin, y + i * (row_h + gutter), 1 - 2 * margin, row_h, n, gutter, "portrait" if i < rows - 1 else "candid")
    elif event == "maternity":
        hero = 0.70 + d0 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, hero, "hero"))
        y = margin + hero + gutter
        inset = 0.55 + d1 * 0.04
        frames.append(Frame((1 - inset) / 2, y, inset, 1 - margin - y, "detail" if d2 == 0 else "candid"))
    elif event == "retirement":
        hero = 0.40 + d0 * 0.03
        frames.append(Frame(0.06, 0.04, 0.78, hero, "hero"))
        frames.append(Frame(0.06, 0.06 + hero, 0.42, 0.90 - hero, "portrait"))
        frames += _vsplit(0.52, 0.06 + hero, 0.42, 0.90 - hero, 2 + d2, gutter, "candid", [1.0 + d1 * 0.05, 0.85, 1.0][: 2 + d2])
    elif event == "upanayanam":
        a = 0.24 + d0 * 0.02
        b = 0.32 + d1 * 0.02
        frames.append(Frame(margin, margin, 1 - 2 * margin, a, "ritual"))
        frames.append(Frame(margin, margin + a + gutter, 1 - 2 * margin, b, "hero"))
        y = margin + a + gutter + b + gutter
        frames += _hsplit(margin, y, 1 - 2 * margin, 1 - margin - y, 2 + d2, gutter, "group")
    elif event == "housewarming":
        door = 0.40 + d0 * 0.03
        frames.append(Frame(margin, margin, door, 1 - 2 * margin, "hero"))
        x = margin + door + gutter
        n = 2 + d2 + extra
        frames += _vsplit(x, margin, 1 - margin - x, 1 - 2 * margin, n, gutter, "detail", [1.2 + d1 * 0.04, 0.9, 0.8, 1.0][:n])
    elif event == "anniversary":
        top = 0.40 + d0 * 0.03
        frames.append(Frame(margin, margin, 1 - 2 * margin, top, "hero"))
        y = margin + top + gutter
        second = 0.28 + d1 * 0.02
        frames.append(Frame(0.12, y, 0.76, second, "portrait"))
        y2 = y + second + gutter
        frames.append(Frame(margin, y2, 1 - 2 * margin, 1 - margin - y2, "candid" if d2 == 0 else "detail"))
    elif event == "annaprasanam":
        hero_h = 0.42 + d0 * 0.03
        hero_w = 0.62 + d2 * 0.1
        frames.append(Frame(0.04, 0.04, hero_w, hero_h, "hero"))
        frames.append(Frame(0.08 + hero_w if hero_w < 0.8 else 0.66, 0.06, 0.28, 0.30, "detail"))
        y = 0.08 + hero_h
        frames += _hsplit(0.04, y, 0.92, 0.92 - y, 2, gutter, "group", [1.0 + d1 * 0.06, 0.9])
    else:
        raise KeyError(event)
    return _clamp(frames)


def _mixed(event: str, variant: int, aspect: float, orientation: str) -> list[Frame]:
    """Formal block and candid block. The split is fixed per event so events cannot collapse."""
    d0, d1, d2 = digits(variant, (5, 5, 2))
    gutter = 0.016
    margin = 0.03
    splits = {
        "wedding": 0.57,
        "reception": 0.47,
        "engagement": 0.63,
        "baby_shower": 0.51,
        "valaikappu": 0.43,
        "birthday": 0.39,
        "corporate": 0.67,
        "maternity": 0.71,
        "retirement": 0.53,
        "upanayanam": 0.59,
        "housewarming": 0.45,
        "anniversary": 0.61,
        "annaprasanam": 0.37,
    }
    split = splits[event]
    extra = _extra_col(aspect) if orientation == "landscape" else _extra_row(aspect)
    if orientation == "portrait":
        frames: list[Frame] = []
        hero_h = split - margin - (0.0 if d2 == 0 else 0.0)
        # Inner ratio changes with the variant; the outer split stays on the event.
        formal_h = split * (0.62 + d0 * 0.04)
        frames.append(Frame(margin, margin, 1 - 2 * margin, formal_h, "hero"))
        if event in {"wedding", "valaikappu", "upanayanam", "engagement", "housewarming"}:
            frames.append(Frame(margin, margin + formal_h + gutter, 1 - 2 * margin, split - (margin + formal_h + gutter), "ritual"))
        y = split + gutter
        n = 2 + (d1 % 3) + extra
        remain = 1 - margin - y
        if event == "corporate":
            frames += _hsplit(margin, y, 1 - 2 * margin, remain * 0.55, min(3, n), gutter, "portrait")
            frames.append(Frame(margin, y + remain * 0.55 + gutter, 1 - 2 * margin, remain * 0.45 - gutter, "candid"))
        elif event == "birthday":
            frames.append(Frame(margin, 1 - margin - remain * 0.6, 1 - 2 * margin, remain * 0.6, "hero"))
        else:
            weights = [1.0 + d1 * 0.05, 0.85, 1.1, 0.9][:n]
            frames += _hsplit(margin, y, 1 - 2 * margin, remain, min(n, 3), gutter, "candid", weights[: min(n, 3)])
        return _clamp(frames)

    left_w = split - margin
    right_x = split + gutter
    right_w = 1 - margin - right_x
    formal = 0.58 + d0 * 0.05
    frames = [Frame(margin, margin, left_w - gutter, formal, "hero")]
    left_kind = "ritual" if event in {"wedding", "valaikappu", "upanayanam", "engagement", "housewarming"} else "portrait"
    if event not in {"maternity"}:
        frames.append(
            Frame(
                margin,
                margin + formal + gutter,
                left_w - gutter,
                1 - margin - (margin + formal + gutter),
                left_kind,
            )
        )
    n_right = 2 + (d1 % 3) + d2 + (extra if event == "corporate" else 0)
    n_right = min(4, max(2, n_right))
    weights = [1.15 + (0.2 if i == (d1 % n_right) else 0) for i in range(n_right)]
    if n_right <= 3 and event != "corporate":
        frames += _vsplit(right_x, margin, right_w, 1 - 2 * margin, n_right, gutter, "candid", weights)
    else:
        mid = 0.42 + d0 * 0.02
        frames += _hsplit(right_x, margin, right_w, mid, 2, gutter, "candid")
        frames += _hsplit(right_x, margin + mid + gutter, right_w, 1 - margin - (margin + mid + gutter), 2, gutter, "portrait")
    return _clamp(frames)


def _stamp_variant(frames: list[Frame], variant: int, orientation: str) -> list[Frame]:
    """Scale the whole spread so each of the 50 indexes is a different drawing.

    The step stays large enough to survive a 12 px snap on a 12-inch side.
    Every frame moves together, so a symmetrical mandap stays symmetrical.
    """
    if not frames:
        return frames
    column = variant % 8
    row = variant // 8
    # Steps are coarser than the pixel snap so neighboring indexes cannot collapse.
    inset_x = 0.02 + row * 0.018
    inset_y = 0.02 + row * 0.016
    shrink = 1.0 - column * 0.04
    span_x = max(0.48, (1.0 - 2 * inset_x) * shrink)
    span_y = max(0.48, (1.0 - 2 * inset_y) * shrink)
    stamped = [
        Frame(
            inset_x + frame.x * span_x,
            inset_y + frame.y * span_y,
            frame.w * span_x,
            frame.h * span_y,
            frame.kind,
        )
        for frame in frames
    ]
    return _clamp(stamped)


def build_frames(
    event: str,
    look: str,
    orientation: str,
    aspect: float,
    index: int,
) -> list[Frame]:
    """Filled spread whose slots stay in a photo-friendly shape and differ per template."""
    if event not in CONFIRMED_EVENTS:
        raise KeyError(event)
    width, height = _canvas_for_aspect(aspect)
    rects = layout_rect(width, height, _layout_code(event, look, index))
    return [Frame(x / width, y / height, w / width, h / height, "open") for x, y, w, h in rects]


def _split_extreme_aspects(frames: list[Frame], page_aspect: float) -> list[Frame]:
    """Break slots whose real pixel shape would slice a person."""
    items = list(frames)
    for _ in range(2):
        nxt: list[Frame] = []
        changed = False
        for frame in items:
            norm = frame.w / frame.h if frame.h else 1
            pixel_aspect = norm * page_aspect
            if pixel_aspect > 2.35 and frame.h >= 0.08:
                gap = min(0.012, frame.w * 0.04)
                half = (frame.w - gap) / 2
                nxt.append(Frame(frame.x, frame.y, half, frame.h, frame.kind))
                nxt.append(Frame(frame.x + half + gap, frame.y, frame.w - half - gap, frame.h, frame.kind))
                changed = True
            elif pixel_aspect < 0.62 and frame.w >= 0.08:
                gap = min(0.012, frame.h * 0.04)
                half = (frame.h - gap) / 2
                nxt.append(Frame(frame.x, frame.y, frame.w, half, frame.kind))
                nxt.append(Frame(frame.x, frame.y + half + gap, frame.w, frame.h - half - gap, frame.kind))
                changed = True
            else:
                nxt.append(frame)
        items = nxt
        if not changed:
            break
    return _clamp(items)


def _close_gaps(frames: list[Frame], event: str, gutter: float = 0.012) -> list[Frame]:
    """Grow each frame up to its neighbours so the spread is not left half empty.

    Growth stays inside the frames' own bounding box, so a smaller variant
    does not jump back to a full-bleed page and collide with another index.
    """
    if len(frames) < 2:
        return frames
    items = list(frames)

    def bounds() -> tuple[float, float, float, float]:
        return (
            min(frame.x for frame in items),
            min(frame.y for frame in items),
            max(frame.x + frame.w for frame in items),
            max(frame.y + frame.h for frame in items),
        )

    def blocks_x(a: Frame, b: Frame) -> bool:
        return a.y < b.y + b.h - 0.004 and b.y < a.y + a.h - 0.004

    def blocks_y(a: Frame, b: Frame) -> bool:
        return a.x < b.x + b.w - 0.004 and b.x < a.x + a.w - 0.004

    for _ in range(2):
        x0, y0, x1, y1 = bounds()
        grown: list[Frame] = []
        for frame in items:
            right = x1
            left = x0
            bottom = y1
            top = y0
            for other in items:
                if other is frame:
                    continue
                if blocks_x(frame, other) and other.x >= frame.x + frame.w - 0.004:
                    right = min(right, other.x - gutter)
                if blocks_x(frame, other) and other.x + other.w <= frame.x + 0.004:
                    left = max(left, other.x + other.w + gutter)
                if blocks_y(frame, other) and other.y >= frame.y + frame.h - 0.004:
                    bottom = min(bottom, other.y - gutter)
                if blocks_y(frame, other) and other.y + other.h <= frame.y + 0.004:
                    top = max(top, other.y + other.h + gutter)
            nx = min(frame.x, max(left, x0))
            ny = min(frame.y, max(top, y0))
            nr = max(frame.x + frame.w, min(right, x1))
            nb = max(frame.y + frame.h, min(bottom, y1))
            if nr - nx < 0.12:
                nx, nr = frame.x, frame.x + frame.w
            if nb - ny < 0.12:
                ny, nb = frame.y, frame.y + frame.h
            grown.append(Frame(nx, ny, nr - nx, nb - ny, frame.kind))
        items = grown
    # A small event-specific shift keeps two different ceremonies from
    # landing on the same rectangles after the gaps are closed.
    shift = CONFIRMED_EVENTS.index(event)
    dx = (shift - 6) * 0.018
    dy = ((shift * 2) % 5 - 2) * 0.02
    nudged = [
        Frame(frame.x + dx, frame.y + dy, frame.w, frame.h, frame.kind)
        for frame in items
    ]
    return _clamp(nudged)


def frames_to_pixels(
    frames: list[Frame],
    width: int,
    height: int,
) -> list[tuple[int, int, int, int, str]]:
    """Snap frames onto the print canvas. Minimum slot side is 240 px."""
    grid = 16
    placed: list[tuple[int, int, int, int, str]] = []
    seen: set[tuple[int, int, int, int]] = set()
    for frame in frames:
        x = int(round(frame.x * width))
        y = int(round(frame.y * height))
        w = int(round(frame.w * width))
        h = int(round(frame.h * height))
        x = max(0, min(x, width - 240))
        y = max(0, min(y, height - 240))
        w = max(240, w)
        h = max(240, h)
        x = (x // grid) * grid
        y = (y // grid) * grid
        w = max(240, (w // grid) * grid)
        h = max(240, (h // grid) * grid)
        if x + w > width:
            w = max(240, ((width - x) // grid) * grid)
        if y + h > height:
            h = max(240, ((height - y) // grid) * grid)
        if x + w > width:
            x = max(0, width - w)
        if y + h > height:
            y = max(0, height - h)
        key = (x, y, w, h)
        nudge = 0
        while key in seen and nudge < 8:
            nudge += 1
            x = min(x + grid, max(0, width - w))
            key = (x, y, w, h)
        seen.add(key)
        placed.append((x, y, w, h, frame.kind))
    return placed


_GRID = 16
# Bands stay inside the aspects the sample photographs can fill without cutting a person.
_PAGE_SPEC: dict[tuple[int, int], dict] = {
    (7200, 3600): {"topos": ((3, 2),), "lo": 1.20, "hi": 1.70},
    (9000, 3600): {"topos": ((3, 2),), "lo": 1.40, "hi": 2.05},
    (10800, 3600): {"topos": ((3, 2),), "lo": 1.75, "hi": 2.20},
    (8400, 4500): {"topos": ((3, 2),), "lo": 1.18, "hi": 1.72},
    (3600, 7200): {"topos": ((2, 2),), "lo": 0.44, "hi": 0.62},
    (3600, 9000): {"topos": ((2, 3),), "lo": 0.48, "hi": 0.62},
    (3600, 10800): {"topos": ((2, 3),), "lo": 0.44, "hi": 0.60},
    (4500, 8400): {"topos": ((2, 2),), "lo": 0.46, "hi": 0.62},
}


def _canvas_for_aspect(aspect: float) -> tuple[int, int]:
    best: tuple[int, int] | None = None
    error = 1e9
    for size in SIZE_ORDER:
        for orientation in ORIENTATIONS:
            width, height = canvas_pixels(size, orientation)
            delta = abs(width / height - aspect)
            if delta < error:
                error = delta
                best = (width, height)
    if best is None or error > 0.02:
        raise ValueError(f"No print canvas for aspect {aspect}")
    return best


def _layout_code(event: str, look: str, index: int) -> int:
    event_i = CONFIRMED_EVENTS.index(event)
    look_i = LOOKS.index(look)
    return (index - 1) + 50 * event_i + 650 * look_i


def _widths(cols: int, base: int, a: int, b: int) -> list[int] | None:
    step = _GRID
    if cols == 2:
        return [base + a * step, base - a * step]
    if cols == 3:
        return [base + a * step, base + b * step, base - (a + b) * step]
    return None


def _heights(rows: int, base: int, c: int, d: int) -> list[int] | None:
    step = _GRID
    if rows == 2:
        return [base + c * step, base - c * step]
    if rows == 3:
        return [base + c * step, base + d * step, base - (c + d) * step]
    return None


def _place_grid(
    margin: int,
    inner_w: int,
    inner_h: int,
    widths: list[int],
    heights: list[int],
    gutter: int,
    page_area: int,
    lo: float,
    hi: float,
) -> tuple[tuple[int, int, int, int], ...] | None:
    if min(widths) < 320 or min(heights) < 320:
        return None
    if any(not (lo <= w / h <= hi) for w in widths for h in heights):
        return None
    if sum(widths) + (len(widths) - 1) * gutter > inner_w:
        return None
    if sum(heights) + (len(heights) - 1) * gutter > inner_h:
        return None
    x0 = ((margin + (inner_w - (sum(widths) + (len(widths) - 1) * gutter)) // 2) // _GRID) * _GRID
    y = ((margin + (inner_h - (sum(heights) + (len(heights) - 1) * gutter)) // 2) // _GRID) * _GRID
    rects: list[tuple[int, int, int, int]] = []
    yy = y
    for cell_h in heights:
        x = x0
        for cell_w in widths:
            rects.append((x, yy, cell_w, cell_h))
            x += cell_w + gutter
        yy += cell_h + gutter
    if sum(w * h for _, _, w, h in rects) / page_area < 0.78:
        return None
    return tuple(rects)


def _collect_family(width: int, height: int, mode: str, limit: int) -> list[tuple[tuple[int, int, int, int], ...]]:
    """One look gets one family so traditional, candid, and mixed are not the same grid."""
    spec = _PAGE_SPEC[(width, height)]
    lo, hi = spec["lo"], spec["hi"]
    found: list[tuple[tuple[int, int, int, int], ...]] = []
    seen: set[tuple] = set()
    gutter = 48 if mode == "gutter" else 32
    page_area = width * height
    topos = spec["topos"]
    if mode == "stacked" and width > height:
        topos = ((3, 2),)
    for cols, rows in topos:
        for margin in (48, 64, 80, 96, 112, 128, 144, 160, 176, 192):
            inner_w = width - 2 * margin
            inner_h = height - 2 * margin
            base_w = ((inner_w - (cols - 1) * gutter) // cols // _GRID) * _GRID
            base_h = ((inner_h - (rows - 1) * gutter) // rows // _GRID) * _GRID
            if base_w < 320 or base_h < 320:
                continue
            for a in range(-28, 29, 2):
                for b in range(-18, 19, 3):
                    widths = _widths(cols, base_w, a, b)
                    if not widths:
                        continue
                    for c in range(-20, 21, 2):
                        for d in range(-12, 13, 3):
                            heights = _heights(rows, base_h, c, d)
                            if not heights:
                                continue
                            widths = list(widths)
                            heights = list(heights)
                            if mode == "gutter":
                                pass
                            elif mode == "wide_left" and len(widths) >= 2:
                                shift = _GRID * (10 + (abs(a) % 6))
                                if widths[-1] - shift >= 320:
                                    widths[0] += shift
                                    widths[-1] -= shift
                                if len(heights) >= 2 and heights[-1] - _GRID * 8 >= 320:
                                    heights[0] += _GRID * 8
                                    heights[-1] -= _GRID * 8
                            elif mode == "stacked" and len(widths) >= 2:
                                widths = list(reversed(widths))
                                if len(heights) >= 2 and heights[-1] - _GRID * 6 >= 320:
                                    heights = list(heights)
                                    heights[0] += _GRID * 6
                                    heights[-1] -= _GRID * 6
                            placed = _place_grid(
                                margin, inner_w, inner_h, widths, heights, gutter, page_area, lo, hi
                            )
                            if placed is None or placed in seen:
                                continue
                            seen.add(placed)
                            found.append(placed)
                            if len(found) >= limit:
                                return found
    return found


def _two_over_three(width: int, height: int, lo: float, hi: float, limit: int, short_top: bool = False):
    """Formal pair on top, three candid frames below. Used for Traditional + Candid."""
    gutter = 32
    found: list[tuple[tuple[int, int, int, int], ...]] = []
    seen: set[tuple] = set()
    page_area = width * height
    for margin in (64, 96, 128, 160, 192):
        inner_w = width - 2 * margin
        inner_h = height - 2 * margin
        span = range(900, 1700, 32) if short_top else range(1600, 3000, 32)
        for top_h in span:
            bot_h = inner_h - gutter - top_h
            if bot_h < 800 or top_h < 800:
                continue
            usable2 = inner_w - gutter
            for split in range(-24, 25, 2):
                left = ((usable2 // 2) // _GRID) * _GRID + split * _GRID
                right = usable2 - left
                if min(left, right) < 400:
                    continue
                if not (lo <= left / top_h <= hi and lo <= right / top_h <= hi):
                    continue
                usable3 = inner_w - 2 * gutter
                base = (usable3 // 3 // _GRID) * _GRID
                for nudge in range(-10, 11, 2):
                    widths = [base + nudge * _GRID, base, usable3 - 2 * base - nudge * _GRID]
                    if min(widths) < 340:
                        continue
                    if any(not (lo <= cell / bot_h <= hi) for cell in widths):
                        continue
                    x0 = margin
                    y = margin
                    rects = [
                        (x0, y, left, top_h),
                        (x0 + left + gutter, y, right, top_h),
                    ]
                    xx = x0
                    for cell in widths:
                        rects.append((xx, y + top_h + gutter, cell, bot_h))
                        xx += cell + gutter
                    key = tuple(rects)
                    if key in seen:
                        continue
                    if sum(w * h for _, _, w, h in key) / page_area < 0.78:
                        continue
                    seen.add(key)
                    found.append(key)
                    if len(found) >= limit:
                        return found
    return found


def _mirror_spread(family, width: int):
    mirrored = []
    for rects in family:
        flipped = tuple(sorted(
            ((width - x - w, y, w, h) for x, y, w, h in rects),
            key=lambda item: (item[1], item[0]),
        ))
        mirrored.append(flipped)
    return mirrored


def _three_over_two(width: int, height: int, lo: float, hi: float, limit: int):
    """Candid pages: three frames over a pair, the reverse of the formal pair."""
    gutter = 32
    found: list[tuple[tuple[int, int, int, int], ...]] = []
    seen: set[tuple] = set()
    page_area = width * height
    for margin in (64, 96, 128, 160):
        inner_w = width - 2 * margin
        inner_h = height - 2 * margin
        for top_h in range(900, 2200, 32):
            bot_h = inner_h - gutter - top_h
            if bot_h < 1000 or top_h < 700:
                continue
            usable3 = inner_w - 2 * gutter
            base = (usable3 // 3 // _GRID) * _GRID
            for nudge in range(-8, 9, 2):
                widths = [base + nudge * _GRID, base, usable3 - 2 * base - nudge * _GRID]
                if min(widths) < 340:
                    continue
                if any(not (lo <= cell / top_h <= hi) for cell in widths):
                    continue
                usable2 = inner_w - gutter
                for split in range(-16, 17, 2):
                    left = ((usable2 // 2) // _GRID) * _GRID + split * _GRID
                    right = usable2 - left
                    if min(left, right) < 400:
                        continue
                    if not (lo <= left / bot_h <= hi and lo <= right / bot_h <= hi):
                        continue
                    x0 = margin
                    y = margin
                    rects = []
                    xx = x0
                    for cell in widths:
                        rects.append((xx, y, cell, top_h))
                        xx += cell + gutter
                    rects.append((x0, y + top_h + gutter, left, bot_h))
                    rects.append((x0 + left + gutter, y + top_h + gutter, right, bot_h))
                    key = tuple(rects)
                    if key in seen:
                        continue
                    if sum(w * h for _, _, w, h in key) / page_area < 0.74:
                        continue
                    seen.add(key)
                    found.append(key)
                    if len(found) >= limit:
                        return found
    return found


def _snap(value: int) -> int:
    return (int(value) // _GRID) * _GRID


def _weighted_sizes(total: int, weights: tuple[float, ...], gap: int) -> list[int] | None:
    count = len(weights)
    usable = total - gap * (count - 1)
    if usable < count * 400:
        return None
    whole = sum(weights) or float(count)
    sizes: list[int] = []
    used = 0
    for index, weight in enumerate(weights):
        if index == count - 1:
            piece = usable - used
        else:
            piece = _snap(usable * weight / whole)
            used += piece
        if piece < 400:
            return None
        sizes.append(piece)
    sizes[-1] = _snap(sizes[-1])
    if sizes[-1] < 400:
        return None
    return sizes


def _from_sizes(
    width: int,
    height: int,
    margin_x: int,
    margin_y: int,
    gutter: int,
    widths: list[int],
    heights: list[int],
    lo: float,
    hi: float,
    margin_bottom: int | None = None,
) -> tuple[tuple[int, int, int, int], ...] | None:
    bottom = margin_y if margin_bottom is None else margin_bottom
    if sum(widths) + gutter * (len(widths) - 1) > width - 2 * margin_x + _GRID:
        return None
    if sum(heights) + gutter * (len(heights) - 1) > height - margin_y - bottom + _GRID:
        return None
    rects: list[tuple[int, int, int, int]] = []
    y = _snap(margin_y)
    for cell_h in heights:
        x = _snap(margin_x)
        for cell_w in widths:
            if cell_w < 400 or cell_h < 400 or not (lo <= cell_w / cell_h <= hi):
                return None
            if x + cell_w > width or y + cell_h > height:
                return None
            rects.append((x, y, cell_w, cell_h))
            x += cell_w + gutter
        y += cell_h + gutter
    area = sum(w * h for _x, _y, w, h in rects)
    if area / float(width * height) < 0.74:
        return None
    return tuple(rects)


def _shift_edges(sizes: list[int], delta: int) -> list[int] | None:
    """Give the first cell `delta` pixels and take them from the last. Zero stays even."""
    if delta == 0:
        return list(sizes)
    out = list(sizes)
    out[0] = _snap(out[0] + delta)
    out[-1] = _snap(out[-1] - delta)
    if min(out) < 400:
        return None
    return out


def _collect_luxury(width: int, height: int, mode: str, limit: int) -> list[tuple[tuple[int, int, int, int], ...]]:
    """Quiet aligned grids.

    Traditional is perfectly even, with a deeper top margin for a serif title.
    Candid is tighter and gives the left column a little more width.
    Traditional + Candid gives the top row a little more height, so the spread
    reads as a formal band over a quieter band.
    """
    spec = _PAGE_SPEC[(width, height)]
    lo, hi = spec["lo"], spec["hi"]
    if width > height:
        cols, rows = 3, 2
    elif height / width >= 2.15:
        cols, rows = 2, 3
    else:
        cols, rows = 2, 2
    found: list[tuple[tuple[int, int, int, int], ...]] = []
    seen: set[tuple] = set()
    if mode == "traditional":
        sides = range(304, 80, -16)
        gutters = (64, 48, 32)
        col_deltas = (0,)
        row_deltas = (0,)
        title_extra = range(256, -16, -16)
    elif mode == "candid":
        sides = range(32, 208, 16)
        gutters = (32, 48)
        col_deltas = (144, 128, 112, 96, 80, 64)
        row_deltas = (0, 32)
        title_extra = (0,)
    else:
        sides = range(96, 304, 16)
        gutters = (32, 48, 64)
        col_deltas = (0,)
        row_deltas = (320, 256, 192, 128, 64)
        title_extra = range(96, -16, -16)
    equal_cols = (1,) * cols
    equal_rows = (1,) * rows
    for side in sides:
        for gutter in gutters:
            for extra in title_extra:
                top = side + (extra if mode != "candid" else 0)
                bottom = side if mode != "mixed" else max(48, side - 16)
                box_w = width - 2 * side
                box_h = height - top - bottom
                widths = _weighted_sizes(box_w, equal_cols, gutter)
                heights = _weighted_sizes(box_h, equal_rows, gutter)
                if widths is None or heights is None:
                    continue
                for col_delta in col_deltas:
                    nudged_w = _shift_edges(widths, col_delta if cols > 1 else 0)
                    if nudged_w is None:
                        continue
                    for row_delta in row_deltas:
                        nudged_h = _shift_edges(heights, row_delta if rows > 1 else 0)
                        if nudged_h is None:
                            continue
                        rects = _from_sizes(
                            width, height, side, top, gutter, nudged_w, nudged_h, lo, hi, bottom
                        )
                        # _from_sizes uses margin_y for the top only; the bottom margin is whatever remains.
                        if rects is None or rects in seen:
                            continue
                        seen.add(rects)
                        found.append(rects)
                        if len(found) >= limit:
                            return found
    return found


@lru_cache(maxsize=8)
def _catalog(width: int, height: int) -> tuple[tuple[tuple[int, int, int, int], ...], ...]:
    def _pad(found: list, limit: int) -> list:
        if len(found) >= limit:
            return found[:limit]
        seen = set(found)
        padded = list(found)
        seeds = list(found) or [tuple()]
        for dy in range(0, 40):
            for dx in range(0, 40):
                if dx == 0 and dy == 0:
                    continue
                for rects in seeds:
                    nudged = []
                    fits = True
                    for x, y, w, h in rects:
                        nx = x + dx * _GRID
                        ny = y + dy * _GRID
                        if nx + w > width - _GRID or ny + h > height - _GRID:
                            fits = False
                            break
                        nudged.append((nx, ny, w, h))
                    key = tuple(nudged)
                    if fits and key not in seen and nudged:
                        seen.add(key)
                        padded.append(key)
                        if len(padded) >= limit:
                            return padded
                if len(padded) >= limit:
                    return padded
        return padded

    from app.template_library.archetypes import styled_catalog

    styled = styled_catalog(width, height)
    even = [item[0] for item in styled[:650]]
    candid = [item[0] for item in styled[650:1300]]
    mixed = [item[0] for item in styled[1300:1950]]
    families = (even, candid, mixed)
    short = [len(family) for family in families]
    if any(count < 650 for count in short):
        raise RuntimeError(f"Look families for {width}x{height} are {short}, need 650 each")
    seen: set[tuple] = set()
    ordered: list[tuple[tuple[int, int, int, int], ...]] = []
    for family in families:
        for rects in family:
            chosen = rects
            if chosen in seen:
                chosen = None
                for step in range(1, 12):
                    nudged = []
                    ok = True
                    for x, y, w, h in rects:
                        nx = x + step * _GRID
                        if nx + w > width - _GRID:
                            ok = False
                            break
                        nudged.append((nx, y, w, h))
                    if ok and tuple(nudged) not in seen:
                        chosen = tuple(nudged)
                        break
            if chosen is None or chosen in seen:
                continue
            seen.add(chosen)
            ordered.append(chosen)
    if len(ordered) < 1950:
        raise RuntimeError(f"Only {len(ordered)} look-distinct layouts for {width}x{height}")
    return tuple(ordered[:1950])


def _merge_across_gutter(
    rects: tuple[tuple[int, int, int, int], ...],
    width: int,
    height: int,
) -> tuple[tuple[int, int, int, int], ...]:
    """Join the pair that meets at the fold into one continuous photograph."""
    mid = width / 2
    pair = None
    for i, left in enumerate(rects):
        for j in range(i + 1, len(rects)):
            right = rects[j]
            a, b = (left, right) if left[0] < right[0] else (right, left)
            if abs(a[1] - b[1]) > 80:
                continue
            if a[0] + a[2] <= mid + 40 and b[0] >= mid - 120:
                pair = (i, j, a, b)
                break
        if pair:
            break
    if pair is None:
        return rects
    i, j, left, right = pair
    merged = (
        left[0],
        min(left[1], right[1]),
        right[0] + right[2] - left[0],
        max(left[3], right[3]),
    )
    kept = [merged]
    for index, rect in enumerate(rects):
        if index not in (i, j):
            kept.append(rect)
    spec = _PAGE_SPEC.get((width, height))
    mw, mh = merged[2], merged[3]
    if spec and mh > 0 and not (spec["lo"] * 0.9 <= mw / mh <= spec["hi"] * 1.15):
        return rects
    kept.sort(key=lambda item: (item[1], item[0]))
    return tuple(kept)


def _slide_off_fold(
    rects: tuple[tuple[int, int, int, int], ...],
    width: int,
) -> tuple[tuple[int, int, int, int], ...]:
    """Keep a slot on one page when it is not wider than a page.

    A slot wider than one page is a real gutter-crossing photograph.
    A narrower slot that merely straddles the centre is slid onto the page
    that already holds most of it, so a face is not forced onto the fold.
    """
    mid = width / 2
    slid = []
    for x, y, w, h in rects:
        if w < width / 2 and x < mid < x + w:
            if (mid - x) >= (x + w - mid):
                x = int(mid - 16 - w)
            else:
                x = int(mid + 16)
            x = max(0, min(x, width - w))
            x = (x // _GRID) * _GRID
        slid.append((x, y, w, h))
    return tuple(slid)


def _ratio_ok(rect: tuple[int, int, int, int], lo: float, hi: float) -> bool:
    _x, _y, w, h = rect
    if w < 400 or h < 400:
        return False
    ratio = w / h
    return lo * 0.92 <= ratio <= hi * 1.08


def _stagger_column(
    rects: tuple[tuple[int, int, int, int], ...],
    width: int,
    height: int,
    code: int,
) -> tuple[tuple[int, int, int, int], ...]:
    """Step a vertical run the way sheet 1_9 steps its capsule column.

    The right edge stays put. Each lower slot starts further right, so the
    masks read as one stepped group. Each slot keeps its own photograph.
    """
    spec = _PAGE_SPEC.get((width, height))
    if spec is None or width <= height or len(rects) < 3:
        return rects
    lo, hi = spec["lo"], spec["hi"]
    items = [list(rect) for rect in rects]
    best: list[int] | None = None
    for index, (x, _y, w, _h) in enumerate(items):
        column = [
            other
            for other, (ox, _oy, ow, _oh) in enumerate(items)
            if abs(ox - x) <= 48 and abs(ow - w) <= 96
        ]
        if len(column) >= 3 and (best is None or len(column) > len(best)):
            best = column
    if not best:
        return rects
    best.sort(key=lambda index: items[index][1])
    step = _GRID * (4 + code % 3)
    changed = False
    for number, index in enumerate(best):
        x, y, w, h = items[index]
        shift = number * step
        nx = ((x + shift) // _GRID) * _GRID
        nw = ((w - shift) // _GRID) * _GRID
        if nx + nw > width:
            nw = ((width - nx) // _GRID) * _GRID
        trial = (nx, y, nw, h)
        if not _ratio_ok(trial, lo, hi):
            continue
        items[index] = [nx, y, nw, h]
        changed = True
    if not changed:
        return rects
    return tuple(tuple(item) for item in items)


def _overlap_window(
    rects: tuple[tuple[int, int, int, int], ...],
    width: int,
    height: int,
) -> tuple[tuple[int, int, int, int], ...]:
    """Pull a neighbour into the largest frame, the way sheet 1_10's frames cut the panel.

    The large frame is one photograph with a hole. The neighbour stays its own photograph.
    """
    spec = _PAGE_SPEC.get((width, height))
    if spec is None or width <= height or len(rects) < 2:
        return rects
    lo, hi = spec["lo"], spec["hi"]
    items = [list(rect) for rect in rects]
    big = max(range(len(items)), key=lambda index: items[index][2] * items[index][3])
    bx, by, bw, bh = items[big]
    nearest: tuple[int, int] | None = None
    for index, (x, y, w, h) in enumerate(items):
        if index == big:
            continue
        overlap_y = min(by + bh, y + h) - max(by, y)
        if overlap_y < 80:
            continue
        if x >= bx:
            gap = x - (bx + bw)
        else:
            gap = bx - (x + w)
        if gap < 0 or gap > 220:
            continue
        if nearest is None or gap < nearest[0]:
            nearest = (gap, index)
    if nearest is None:
        return rects
    gap, index = nearest
    x, y, w, h = items[index]
    overlap = max(_GRID * 8, (int(0.22 * w) // _GRID) * _GRID)
    if x >= bx:
        nx = x - (gap + overlap)
    else:
        nx = x + (gap + overlap)
    nx = max(0, min(nx, width - w))
    nx = (nx // _GRID) * _GRID
    trial = (nx, y, w, h)
    if not _ratio_ok(trial, lo, hi):
        return rects
    # Don't land on top of a third frame.
    for other, (ox, oy, ow, oh) in enumerate(items):
        if other in {index, big}:
            continue
        ix = min(nx + w, ox + ow) - max(nx, ox)
        iy = min(y + h, oy + oh) - max(y, oy)
        if ix > 20 and iy > 20:
            return rects
    items[index] = [nx, y, w, h]
    return tuple(tuple(item) for item in items)


def layout_rect(width: int, height: int, code: int) -> tuple[tuple[int, int, int, int], ...]:
    catalog = _catalog(width, height)
    if code < 0 or code >= len(catalog):
        raise IndexError(f"layout code {code} outside {len(catalog)}")
    return catalog[code]


def layout_shapes(width: int, height: int, code: int) -> tuple[str, ...]:
    from app.template_library.archetypes import styled_catalog

    styled = styled_catalog(width, height)
    if code < 0 or code >= len(styled):
        return tuple(["rect"] * len(layout_rect(width, height, code)))
    shapes = styled[code][1]
    rects = styled[code][0]
    if len(shapes) != len(rects):
        return tuple(["rect"] * len(rects))
    return shapes


def slots_touch(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    """True when two slots share an edge, so they must not repeat a slot type."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    gap_x = max(bx - (ax + aw), ax - (bx + bw))
    gap_y = max(by - (ay + ah), ay - (by + bh))
    overlap_x = min(ax + aw, bx + bw) - max(ax, bx)
    overlap_y = min(ay + ah, by + bh) - max(ay, by)
    if gap_x <= 40 and overlap_y > 40:
        return True
    if gap_y <= 40 and overlap_x > 40:
        return True
    return False
