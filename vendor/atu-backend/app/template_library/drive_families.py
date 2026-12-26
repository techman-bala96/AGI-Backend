"""Both-page spread architectures for the heirloom library.

Traditional is a formal, symmetric language: arched portraits, matched pages,
and a ceremony band that crosses the fold only when the photographs can fill it.

Candid is asymmetric: a fold-spanning hero, a tall panel beside a stack, or a
capsule column. Traditional + Candid puts one formal page beside one candid page.

Every sheet uses both pages (or both halves of a portrait sheet). Frames stay
inside the aspects the sample photographs can fill, so a spread is not collapsed
into one picture and a blank page.
"""
from __future__ import annotations

from functools import lru_cache

from app.template_library.print_spec import CONFIRMED_EVENTS

_GRID = 16
# Widest band a face-free or group photograph in this library can fill cleanly.
_HERO = {
    "wedding": 2.00,
    "reception": 1.70,
    "engagement": 1.55,
    "baby_shower": 1.70,
    "valaikappu": 1.55,
    "birthday": 1.55,
    "corporate": 1.70,
    "maternity": 1.55,
    "retirement": 1.40,
    "upanayanam": 1.40,
    "housewarming": 1.55,
    "anniversary": 1.40,
    "annaprasanam": 1.40,
}
_PORTRAIT = 0.75
_WIDE = 1.40

_TRADITIONAL = ("fold_band", "formal_stack", "weighted_arches", "twin_arch", "twin_wide")
_CANDID = ("fold_hero", "bleed_panel", "capsules", "trio_wide", "hero_bottom")
_MIXED = ("paired", "paired_flip", "hero_arches", "arch_capsules", "formal_page")


def _snap(value: float) -> int:
    return int(value) // _GRID * _GRID


def _min_side(width: int, height: int) -> int:
    return max(640, int(min(width, height) * 0.18))


def _frame(
    box: tuple[int, int, int, int],
    aspect: float,
    align_x: str = "center",
    align_y: str = "center",
) -> tuple[int, int, int, int] | None:
    """Largest rectangle of `aspect` inside the box."""
    x, y, bw, bh = box
    x, y, bw, bh = _snap(x), _snap(y), _snap(bw), _snap(bh)
    if bw < 480 or bh < 480 or aspect <= 0:
        return None
    if bw / max(bh, 1) >= aspect:
        height = bh
        width = _snap(height * aspect)
        if width > bw or width < 480:
            width = bw
            height = _snap(width / aspect)
    else:
        width = bw
        height = _snap(width / aspect)
        if height > bh or height < 480:
            height = bh
            width = _snap(height * aspect)
    if width < 480 or height < 480 or width > bw or height > bh:
        return None
    if abs(width / height - aspect) > 0.07:
        return None
    if align_x == "left":
        fx = x
    elif align_x == "right":
        fx = x + bw - width
    else:
        fx = x + (bw - width) / 2
    if align_y == "top":
        fy = y
    elif align_y == "bottom":
        fy = y + bh - height
    else:
        fy = y + (bh - height) / 2
    return (_snap(fx), _snap(fy), width, height)


def _shrink(box: tuple[int, int, int, int], amount: float) -> tuple[int, int, int, int]:
    x, y, w, h = box
    if amount <= 0:
        return box
    dx = _snap(w * amount / 2)
    dy = _snap(h * amount / 2)
    return (x + dx, y + dy, max(0, w - 2 * dx), max(0, h - 2 * dy))


def _pages(
    width: int, height: int, outer: int, gap: int, top: int
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Left/right pages on a landscape sheet, top/bottom halves on a portrait sheet."""
    outer = _snap(max(outer, 0))
    gap = _snap(max(gap, _GRID))
    top = _snap(max(top, 0))
    if width >= height:
        mid = _snap(width / 2)
        left = (outer, top, mid - outer - gap, height - top - outer)
        right = (mid + gap, top, width - (mid + gap) - outer, height - top - outer)
        return left, right
    mid = _snap(height / 2)
    upper = (outer, top, width - 2 * outer, mid - top - gap)
    lower = (outer, mid + gap, width - 2 * outer, height - (mid + gap) - outer)
    return upper, lower


def _split(box: tuple[int, int, int, int], count: int, gutter: int) -> list[tuple[int, int, int, int]] | None:
    x, y, w, h = box
    gutter = _snap(gutter)
    if count < 1:
        return None
    inner = h - gutter * (count - 1)
    if inner < count * 480:
        return None
    step = _snap(inner / count)
    if step < 480:
        return None
    boxes = []
    cursor = y
    for index in range(count):
        height = step if index < count - 1 else _snap(y + h - cursor)
        if height < 480:
            return None
        boxes.append((x, _snap(cursor), w, height))
        cursor += height + gutter
    return boxes


def _overlaps(rects: list[tuple[int, int, int, int]]) -> bool:
    for i, (ax, ay, aw, ah) in enumerate(rects):
        for bx, by, bw, bh in rects[i + 1 :]:
            if min(ax + aw, bx + bw) - max(ax, bx) > 8 and min(ay + ah, by + bh) - max(ay, by) > 8:
                return True
    return False


def _coverage(rects: list[tuple[int, int, int, int]], width: int, height: int) -> tuple[float, float, float]:
    if width >= height:
        mid = width / 2
        page = mid * height
        left = right = 0.0
        for x, _y, w, h in rects:
            left += max(0.0, min(x + w, mid) - max(x, 0)) * h
            right += max(0.0, min(x + w, width) - max(x, mid)) * h
        return left / page, right / page, (left + right) / float(width * height)
    mid = height / 2
    page = width * mid
    top = bottom = 0.0
    for _x, y, w, h in rects:
        top += max(0.0, min(y + h, mid) - max(y, 0)) * w
        bottom += max(0.0, min(y + h, height) - max(y, mid)) * w
    return top / page, bottom / page, (top + bottom) / float(width * height)


def _valid(rects: list[tuple[int, int, int, int]], width: int, height: int) -> bool:
    if len(rects) < 2 or _overlaps(rects):
        return False
    side = _min_side(width, height)
    for x, y, w, h in rects:
        if w < side or h < side:
            return False
        if x < 0 or y < 0 or x + w > width or y + h > height:
            return False
        if not 0.62 <= w / h <= 2.25:
            return False
    first, second, total = _coverage(rects, width, height)
    floor = 0.40 if min(width, height) >= 4200 else 0.28
    return first >= 0.22 and second >= 0.22 and total >= floor


def _crosses(rect: tuple[int, int, int, int], width: int, height: int) -> bool:
    x, y, w, h = rect
    if width >= height:
        mid = width / 2
        wing = max(240, width * 0.06)
        return x <= mid - wing and x + w >= mid + wing
    mid = height / 2
    wing = max(240, height * 0.06)
    return y <= mid - wing and y + h >= mid + wing


def _hero_band(
    width: int,
    height: int,
    aspect: float,
    margin: int,
    at_end: bool,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], tuple[int, int, int, int]] | None:
    """A fold-crossing photograph plus one support frame on each page."""
    margin = _snap(margin)
    gutter = 64
    if width >= height:
        span = width - 2 * margin
        support = _snap(max(height * 0.34, _min_side(width, height) + 80))
        hero_h = _snap(height - support - gutter - margin - _snap(margin * 0.6))
        hero_w = _snap(min(span, hero_h * aspect))
        hero_h = _snap(hero_w / aspect)
        if hero_h < _min_side(width, height):
            return None
        hero_x = _snap((width - hero_w) / 2)
        if at_end:
            hero_y = _snap(height - margin - hero_h)
            support_y = margin
            support_h = _snap(hero_y - gutter - support_y)
        else:
            hero_y = margin
            support_y = _snap(hero_y + hero_h + gutter)
            support_h = _snap(height - margin - support_y)
        hero = (hero_x, hero_y, hero_w, hero_h)
        if not _crosses(hero, width, height) or support_h < _min_side(width, height):
            return None
        left, right = _pages(width, height, margin, 48, 0)
        left_box = (left[0], support_y, left[2], support_h)
        right_box = (right[0], support_y, right[2], support_h)
        return hero, left_box, right_box
    span = height - 2 * margin
    support = _snap(max(width * 0.30, _min_side(width, height) + 40))
    hero_w = _snap(width - 2 * margin)
    hero_h = _snap(min(span * 0.42, hero_w / aspect))
    hero_w = _snap(min(width - 2 * margin, hero_h * aspect))
    hero_h = _snap(hero_w / aspect)
    hero_x = _snap((width - hero_w) / 2)
    if at_end:
        hero_y = _snap(height - margin - hero_h)
    else:
        hero_y = _snap((height - hero_h) / 2)
    hero = (hero_x, hero_y, hero_w, hero_h)
    if not _crosses(hero, width, height):
        return None
    upper, lower = _pages(width, height, margin, 48, margin)
    # Keep the supports in the part of each half the hero does not cover.
    upper_box = (upper[0], upper[1], upper[2], max(0, hero[1] - gutter - upper[1]))
    lower_y = hero[1] + hero[3] + gutter
    lower_box = (lower[0], lower_y, lower[2], max(0, lower[1] + lower[3] - lower_y))
    if upper_box[3] < _min_side(width, height) or lower_box[3] < _min_side(width, height):
        return None
    return hero, upper_box, lower_box


def _compose(name: str, width: int, height: int, event: str, margin: int, shrink: float, flip: bool):
    margin = max(48, _snap(margin))
    gutter = 64
    title = 200 if width >= height else 160
    portrait_shape = "arch"
    wide = _WIDE
    hero_aspect = _HERO[event]
    left, right = _pages(width, height, margin, 56, title if name != "bleed_panel" else margin)
    if shrink:
        left, right = _shrink(left, shrink), _shrink(right, shrink)

    def pack(items: list[tuple[tuple[int, int, int, int] | None, str]]):
        if any(rect is None for rect, _shape in items):
            return None
        rects = [rect for rect, _shape in items if rect is not None]
        shapes = tuple(shape for _rect, shape in items)
        if not _valid(rects, width, height):
            return None
        return tuple(rects), shapes

    if name == "twin_arch":
        # One framed portrait and one wide photograph. A second portrait slot
        # cannot be filled when the event has only one distinct person frame.
        align = "top" if flip else "center"
        wide_box, arch_box = (left, right) if flip else (right, left)
        return pack([
            (_frame(arch_box, _PORTRAIT, "center", align), portrait_shape),
            (_frame(wide_box, wide, "center", align), "rect"),
        ])

    if name == "twin_wide":
        align = "bottom" if flip else "center"
        return pack([
            (_frame(left, wide, "center", align), "rect"),
            (_frame(right, wide, "center", align), "rect"),
        ])

    if name == "weighted_arches":
        primary, stack = (right, left) if flip else (left, right)
        parts = _split(stack, 2, gutter)
        if not parts:
            return None
        return pack([
            (_frame(primary, _PORTRAIT), portrait_shape),
            (_frame(parts[0], wide), "rect"),
            (_frame(parts[1], wide), "rect"),
        ])

    if name in {"formal_stack", "formal_page"}:
        def page_stack(box, swap: bool):
            x, y, w, h = box
            land_h = _snap(min(w / wide, h * 0.46))
            if land_h < _min_side(width, height):
                return None
            port_h = _snap(h - land_h - gutter)
            if port_h < _min_side(width, height):
                return None
            if swap:
                upper = (x, y, w, land_h)
                lower = (x, y + land_h + gutter, w, port_h)
                return [
                    (_frame(upper, wide), "rect"),
                    (_frame(lower, _PORTRAIT), portrait_shape),
                ]
            upper = (x, y, w, port_h)
            lower = (x, y + port_h + gutter, w, land_h)
            return [
                (_frame(upper, _PORTRAIT), portrait_shape),
                (_frame(lower, wide), "rect"),
            ]

        left_items = page_stack(left, flip)
        right_items = page_stack(right, flip)
        if not left_items or not right_items:
            return None
        # One portrait frame only. The facing page is a single wide photograph.
        portrait_item = left_items[0] if not flip else left_items[-1]
        return pack([portrait_item, left_items[1] if portrait_item is left_items[0] else left_items[0], (_frame(right, wide), "rect")])

    if name == "fold_band":
        band = _hero_band(width, height, hero_aspect, margin, flip)
        if band is None:
            return None
        hero, box_a, box_b = band
        return pack([
            (_frame(box_a, _PORTRAIT), portrait_shape),
            (_frame(box_b, wide), "rect"),
            (hero, "rect"),
        ])

    if name in {"fold_hero", "hero_bottom", "hero_arches"}:
        band = _hero_band(width, height, hero_aspect if name != "hero_arches" else wide, margin, name == "hero_bottom" or flip)
        if band is None:
            return None
        hero, box_a, box_b = band
        if name == "hero_arches":
            return pack([
                (hero, "rect"),
                (_frame(box_a, _PORTRAIT), portrait_shape),
                (_frame(box_b, wide), "rect"),
            ])
        # One support stays portrait-shaped so the spread is not three crops
        # of the same two wide photographs.
        return pack([
            (hero, "rect"),
            (_frame(box_a, wide), "rect"),
            (_frame(box_b, _PORTRAIT), "rect"),
        ])

    if name in {"bleed_panel", "paired", "paired_flip"}:
        panel_side = "second" if (name == "paired_flip" or (name == "bleed_panel" and flip)) else "first"
        panel_box, stack_box = (right, left) if panel_side == "second" else (left, right)
        parts = _split(stack_box, 2, gutter)
        if not parts:
            return None
        panel_shape = "rect" if name == "bleed_panel" else portrait_shape
        align = "left" if panel_box[0] <= right[0] and width >= height else "center"
        if width < height:
            align = "top" if panel_box[1] <= right[1] else "center"
        return pack([
            (_frame(panel_box, _PORTRAIT, align, "center" if width >= height else align), panel_shape),
            (_frame(parts[0], wide), "rect"),
            (_frame(parts[1], wide), "rect"),
        ])

    if name == "trio_wide":
        panel_box, stack_box = (right, left) if flip else (left, right)
        parts = _split(stack_box, 2, gutter)
        if not parts:
            return None
        return pack([
            (_frame(panel_box, wide, "left" if not flip else "right", "center"), "rect"),
            (_frame(parts[0], wide), "rect"),
            (_frame(parts[1], _PORTRAIT), "rect"),
        ])

    if name in {"capsules", "arch_capsules"}:
        count = 2
        host, column = (right, left) if flip and name == "arch_capsules" else (left, right)
        parts = _split(column, count, 48)
        if not parts:
            return None
        items = [(_frame(host, _PORTRAIT), portrait_shape if name == "arch_capsules" else "rect")]
        for part in parts:
            made = _frame(part, wide, "right" if width >= height else "center", "center")
            items.append((made, "capsule"))
        return pack(items)

    return None


def _attempt(look: str, width: int, height: int, event: str, event_i: int, variant: int, attempt: int):
    recipes = {"traditional": _TRADITIONAL, "candid": _CANDID, "traditional_candid": _MIXED}[look]
    recipe = recipes[(variant + attempt) % len(recipes)]
    step = (variant // len(recipes) + attempt // len(recipes)) % 10
    margin = 64 + (step % 5) * 32 + event_i * 16 + (16 if look == "candid" else 0)
    if look == "traditional_candid":
        margin += 16
    shrink = 0.08 if step >= 5 else 0.0
    flip = (step + attempt) % 2 == 1
    margin += (attempt % 7) * 16
    return _compose(recipe, width, height, event, margin, shrink, flip)


def _stamp(rects: tuple, width: int, height: int, token: int):
    """Pull a few grid steps off each frame so two ceremonies cannot share a geometry.

    The aspect stays inside the photograph band. A frame that did not cross the
    fold is not pushed onto it.
    """
    cut = (token % 17) * _GRID
    dx = ((token // 17) % 8) * _GRID
    dy = ((token // 136) % 5) * _GRID
    side = _min_side(width, height)
    moved = []
    for index, (x, y, w, h) in enumerate(rects):
        aspect = w / h
        shrink = cut if index == 0 else cut // 2
        if w >= h:
            width_2 = w - shrink
            height_2 = _snap(width_2 / aspect)
        else:
            height_2 = h - shrink
            width_2 = _snap(height_2 * aspect)
        if width_2 < side or height_2 < side or abs(width_2 / max(height_2, 1) - aspect) > 0.08:
            width_2, height_2 = w, h
        nx = _snap(min(max(0, x + (dx if index % 2 == 0 else 0)), width - width_2))
        ny = _snap(min(max(0, y + (dy if index % 2 == 1 else 0)), height - height_2))
        trial = (nx, ny, width_2, height_2)
        if _crosses(trial, width, height) and not _crosses((x, y, w, h), width, height):
            nx = x
            trial = (nx, ny, width_2, height_2)
        if nx < 0 or ny < 0 or nx + width_2 > width or ny + height_2 > height:
            return None
        moved.append(trial)
    if not _valid(moved, width, height):
        return None
    return tuple(moved)


def _build_family(width: int, height: int, look: str, seen: set[tuple]) -> list[tuple[tuple, tuple[str, ...]]]:
    built: list[tuple[tuple, tuple[str, ...]]] = []
    for event_i, event in enumerate(CONFIRMED_EVENTS):
        for variant in range(50):
            chosen = None
            token = {"traditional": 0, "candid": 700, "traditional_candid": 1400}[look]
            token += event_i * 50 + variant
            for attempt in range(64):
                made = _attempt(look, width, height, event, event_i, variant, attempt)
                if made is None:
                    continue
                rects, shapes = made
                stamped = _stamp(rects, width, height, token + attempt * 19)
                if stamped is None or len(shapes) != len(stamped) or stamped in seen:
                    continue
                seen.add(stamped)
                chosen = (stamped, shapes)
                break
            if chosen is None:
                raise RuntimeError(
                    f"No both-page sheet for {look} {event} {width}x{height} variant {variant + 1}"
                )
            built.append(chosen)
    return built


@lru_cache(maxsize=8)
def styled_catalog(width: int, height: int) -> tuple[tuple[tuple, tuple[str, ...]], ...]:
    """1,950 sheets: 650 traditional, 650 candid, 650 traditional + candid."""
    seen: set[tuple] = set()
    ordered: list[tuple[tuple, tuple[str, ...]]] = []
    for look in ("traditional", "candid", "traditional_candid"):
        family = _build_family(width, height, look, seen)
        if len(family) != 650:
            raise RuntimeError(f"{look} produced {len(family)} sheets for {width}x{height}")
        ordered.extend(family)
    if len(ordered) != 1950:
        raise RuntimeError(f"Only {len(ordered)} architectural sheets for {width}x{height}")
    return tuple(ordered)
