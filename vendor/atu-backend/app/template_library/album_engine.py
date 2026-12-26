"""Designed album spreads and a head-safe preview fill for every catalog cell.

Layout
------
Every spread is drawn from a photographer's vocabulary: full-bleed hero, panorama
across the fold, 2/3 + 1/3, diptych, triptych strip, 4-up with wide gutters, a
single photograph on a big white margin, a title page, and a detail cluster.
Fifty spreads follow a rhythm of hero, quiet, busy, quiet. Traditional is formal,
symmetric, and framed with a foil rule. Candid is borderless, asymmetric, and
keeps more white space. Traditional + Candid frames the formal chapters only.

Fill
----
A photograph is used once per cell. Every slot of a spread must be filled with a
photograph of that spread's chapter (or a detail still of the same event in a
detail slot), with every head whole and headroom measured from the head box. A
spread that cannot be filled completely is not left half blank: it is marked for
manual review with the reason, and its slots stay empty placeholders.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.template_library.head_region import Head, crop_problems, head_safe_crop, window_report
from app.template_library.print_spec import CONFIRMED_EVENTS, LOOKS, TEMPLATES_PER_CELL, canvas_pixels

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "fixtures" / "spread_library" / "photo_registry.json"
SAMPLES = ROOT / "fixtures" / "spread_library" / "sample_images"
PREVIEW_LONG_SIDE = 2000
MAX_PREVIEW_UPSCALE = 2.0
FOLD_ZONE = 0.035
# A frame across the fold also keeps faces clear of the fold by this share of its own width.
FOLD_SLOT_SHARE = 0.045

# ---------------------------------------------------------------- look styling

LOOK_STYLE = {
    "traditional": {"margin": 0.085, "gutter": 0.024, "frame": True, "zoom": 1.0, "symmetric": True},
    "candid": {"margin": 0.062, "gutter": 0.012, "frame": False, "zoom": 0.82, "symmetric": False},
    "traditional_candid": {"margin": 0.072, "gutter": 0.018, "frame": True, "zoom": 0.92, "symmetric": True},
}

EVENT_THEME = {
    # paper, foil accent, ink
    "wedding": ((246, 240, 228), (176, 132, 58), (52, 30, 24)),
    "reception": ((242, 238, 236), (168, 112, 104), (44, 32, 36)),
    "engagement": ((245, 239, 236), (186, 128, 112), (54, 34, 34)),
    "baby_shower": ((240, 244, 240), (122, 156, 136), (36, 52, 46)),
    "valaikappu": ((247, 239, 226), (170, 104, 60), (62, 30, 22)),
    "birthday": ((248, 241, 238), (204, 112, 92), (58, 36, 40)),
    "corporate": ((240, 241, 242), (96, 110, 128), (28, 34, 44)),
    "maternity": ((244, 239, 234), (164, 126, 110), (48, 36, 32)),
    "retirement": ((241, 239, 232), (134, 116, 76), (38, 36, 30)),
    "upanayanam": ((246, 240, 222), (182, 136, 48), (60, 40, 18)),
    "housewarming": ((240, 242, 234), (122, 134, 82), (40, 46, 30)),
    "anniversary": ((246, 238, 236), (150, 84, 96), (52, 28, 36)),
    "annaprasanam": ((245, 242, 230), (168, 140, 70), (50, 42, 24)),
}

EVENT_TITLE = {
    "wedding": "The Wedding", "reception": "The Reception", "engagement": "The Engagement",
    "baby_shower": "The Baby Shower", "valaikappu": "Valaikappu", "birthday": "The Birthday",
    "corporate": "The Gathering", "maternity": "Maternity", "retirement": "The Retirement",
    "upanayanam": "Upanayanam", "housewarming": "Griha Pravesam", "anniversary": "The Anniversary",
    "annaprasanam": "Annaprasanam",
}

FORMAL_SHOTS = {"portrait", "couple_portrait", "group_photo", "ritual_shot", "thaali_tying", "ring_exchange", "venue", "details_props", "kolam_vilakku"}

# ---------------------------------------------------------------- data shapes


@dataclass(frozen=True)
class TextBlock:
    kind: str  # title | folio
    x: int
    y: int
    w: int
    h: int
    text: str
    sub: str = ""
    align: str = "center"


@dataclass(frozen=True)
class Placed:
    file: str
    crop: tuple[int, int, int, int]
    headroom_face: float | None
    upscale: float


@dataclass
class Page:
    spread: object
    placed: list
    review: str | None = None


@dataclass
class Cell:
    event: str
    look: str
    orientation: str
    size: str
    pages: list = field(default_factory=list)

    @property
    def filled(self) -> int:
        return sum(1 for p in self.pages if p.review is None)

    @property
    def review(self) -> int:
        return sum(1 for p in self.pages if p.review is not None)


# ---------------------------------------------------------------- layout vocabulary
# Rects are (x, y, w, h, role) in a landscape spread of width W and height H.
# role: hero | support | detail


def _page(side: int, W: float) -> tuple[float, float]:
    return (0.0, W / 2) if side == 0 else (W / 2, W)


def _mod_full(side, W, H, s, v):
    x0, x1 = _page(side, W)
    if s["frame"]:
        m = s["margin"] * H * 0.55
        return [(x0 + m, m, x1 - x0 - 2 * m, H - 2 * m, "hero")], []
    # Bleeds to three edges; the spine gap and top band are each event's own.
    bleed = 0.012 * s.get("occ", 0) * H
    spine = 0.004 * s.get("spine", 0) * H
    if side == 0:
        return [(x0, bleed, x1 - x0 - spine, H - 2 * bleed, "hero")], []
    return [(x0 + spine, bleed, x1 - x0 - spine, H - 2 * bleed, "hero")], []


def _mod_margin_single(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * (1.15 + 0.08 * (v % 3))
    w = pw - 2 * m
    h = min(H - 2 * m * 0.9, w * (0.78 if v % 2 else 1.18))
    x = x0 + m if s["symmetric"] else x0 + m * (0.6 if side == 0 else 1.4)
    y = (H - h) / 2 if s["symmetric"] else (H - h) * (0.42 + 0.08 * (v % 2))
    return [(x, y, w, h, "hero")], []


def _mod_title(side, W, H, s, v, chapter_title="", sub=""):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * 1.6
    if s["symmetric"]:
        return [], [("title", x0 + m, H * 0.36, pw - 2 * m, H * 0.28, "center")]
    return [], [("title", x0 + m, H * (0.58 + 0.04 * (v % 2)), pw - 2 * m, H * 0.24, "left")]


def _mod_title_photo(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * 1.2
    th = H * 0.24
    if v % 2 == 0:
        return [(x0 + m, m + th, pw - 2 * m, H - 2 * m - th, "hero")], [("title", x0 + m, m * 0.6, pw - 2 * m, th, "center" if s["symmetric"] else "left")]
    return [(x0 + m, m, pw - 2 * m, H - 2 * m - th, "hero")], [("title", x0 + m, H - m * 0.6 - th, pw - 2 * m, th, "center" if s["symmetric"] else "left")]


def _mod_two_stack(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H
    g = s["gutter"] * H * 1.6
    split = 0.5 if s["symmetric"] else (0.58 if v % 2 else 0.42)
    inner = H - 2 * m - g
    top = inner * split
    return [
        (x0 + m, m, pw - 2 * m, top, "support"),
        (x0 + m, m + top + g, pw - 2 * m, inner - top, "support"),
    ], []


def _mod_two_side(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * 1.15
    g = s["gutter"] * H * 1.6
    w = (pw - 2 * m - g) / 2
    h = H - 2 * m
    if not s["symmetric"]:
        return [(x0 + m, m, w, h * 0.86, "support"), (x0 + m + w + g, m + h * 0.14, w, h * 0.86, "support")], []
    return [(x0 + m, m, w, h, "support"), (x0 + m + w + g, m, w, h, "support")], []


def _mod_strip3(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * 1.1
    g = s["gutter"] * H * 1.2
    w = (pw - 2 * m - 2 * g) / 3
    h = min(H - 2 * m, w * 2.1)
    y = (H - h) / 2
    return [(x0 + m + i * (w + g), y, w, h, "support") for i in range(3)], []


def _mod_four(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H * 1.05
    g = s["gutter"] * H * 2.2
    w = (pw - 2 * m - g) / 2
    h = (H - 2 * m - g) / 2
    return [
        (x0 + m + c * (w + g), m + r * (h + g), w, h, "support" if (r + c) % 2 == 0 else "detail")
        for r in range(2)
        for c in range(2)
    ], []


def _mod_two_thirds(side, W, H, s, v):
    x0, x1 = _page(side, W)
    pw = x1 - x0
    m = s["margin"] * H
    g = s["gutter"] * H * 1.6
    big = (pw - 2 * m - g) * 0.64
    small = pw - 2 * m - g - big
    h = H - 2 * m
    if (side == 0) == (v % 2 == 0):
        return [(x0 + m, m, big, h, "hero"), (x0 + m + big + g, m + h * 0.30, small, h * 0.70, "detail")], []
    return [(x0 + m + small + g, m, big, h, "hero"), (x0 + m, m, small, h * 0.70, "detail")], []


def _sp_panorama(W, H, s, v):
    if s["frame"]:
        m = s["margin"] * H * 0.7
        return [(m, m, W - 2 * m, H - 2 * m, "hero")], []
    band = (0.014 * s.get("occ", 0) + 0.005 * s.get("spine", 0)) * H
    return [(0, band, W, H - 2 * band, "hero")], []


def _sp_hero_plus(W, H, s, v):
    m = s["margin"] * H * (0.0 if not s["frame"] else 0.7)
    g = s["gutter"] * H * 1.6
    hero_w = W * 0.64
    col_x = hero_w + g
    col_w = W - col_x - max(m, s["margin"] * H)
    h = H - 2 * max(m, s["margin"] * H)
    top = max(m, s["margin"] * H)
    rects = [(m, m, hero_w - m, H - 2 * m, "hero"), (col_x, top, col_w, (h - g) / 2, "support"), (col_x, top + (h - g) / 2 + g, col_w, (h - g) / 2, "detail")]
    if v % 2:
        rects = [(W - x - w, y, w, hh, r) for x, y, w, hh, r in rects]
    return rects, []


def _sp_cluster(W, H, s, v):
    """One medium picture and three small details around a title: a detail cluster."""
    m = s["margin"] * H * 1.1
    g = s["gutter"] * H * 1.8
    left_w = W / 2 - 2 * m
    main = (m, m, left_w, H - 2 * m, "hero")
    rx = W / 2 + m
    rw = W / 2 - 2 * m
    cw = (rw - g) / 2
    ch = (H - 2 * m - g) * 0.5
    rects = [main, (rx, m, cw, ch, "detail"), (rx + cw + g, m, cw, ch, "detail"), (rx, m + ch + g, cw, ch * 0.9, "detail")]
    texts = [("title", rx + cw + g, m + ch + g, cw, ch * 0.9, "left" if not s["symmetric"] else "center")]
    if v % 2:
        rects = [(W - x - w, y, w, hh, r) for x, y, w, hh, r in rects]
        texts = [(k, W - x - w, y, w, hh, a) for k, x, y, w, hh, a in texts]
    return rects, texts


PAGE_MODULES = {
    "full": _mod_full,
    "margin": _mod_margin_single,
    "title": _mod_title,
    "title_photo": _mod_title_photo,
    "two_stack": _mod_two_stack,
    "two_side": _mod_two_side,
    "strip3": _mod_strip3,
    "four": _mod_four,
    "two_thirds": _mod_two_thirds,
}
SPREAD_MODULES = {"panorama": _sp_panorama, "hero_plus": _sp_hero_plus, "cluster": _sp_cluster}

# Each pattern: (name, energy, left, right) or (name, energy, spread module)
PATTERNS = {
    "hero": [
        ("panorama", "panorama"),
        ("full|margin", ("full", "margin")),
        ("hero_plus", "hero_plus"),
        ("title|full", ("title", "full")),
        ("full|full", ("full", "full")),
    ],
    "quiet": [
        ("title|margin", ("title", "margin")),
        ("margin|margin", ("margin", "margin")),
        ("margin|title_photo", ("margin", "title_photo")),
        ("title_photo|margin", ("title_photo", "margin")),
        ("title|two_side", ("title", "two_side")),
    ],
    "busy": [
        ("four|title", ("four", "title")),
        ("cluster", "cluster"),
        ("strip3|title", ("strip3", "title")),
        ("two_stack|title_photo", ("two_stack", "title_photo")),
        ("two_thirds|margin", ("two_thirds", "margin")),
    ],
}
RHYTHM = ("hero", "quiet", "busy", "quiet")


# A photographer does not put a group into a tall strip, or a single portrait across a panorama.
TALL_PATTERNS = {"strip3|title", "title|two_side"}
WIDE_PATTERNS = {"panorama", "hero_plus"}
WIDE_SUBJECT_SHOTS = {"group_photo", "couple_portrait", "ritual_shot", "thaali_tying", "cake_cutting", "venue", "ring_exchange"}
TALL_SUBJECT_SHOTS = {"portrait"}


def pattern_options(index: int, look: str, event_n: int) -> list[tuple[str, object, int]]:
    """Candidate patterns for this place in the rhythm, preferred one first."""
    i = index - 1
    energy = RHYTHM[i % 4]
    options = PATTERNS[energy]
    turn = i // 4
    start = (turn + event_n + LOOKS.index(look) * 2) % len(options)
    variant = (turn // len(options)) + (i % 2)
    return [(*options[(start + k) % len(options)], variant) for k in range(len(options))]


def pattern_for(index: int, look: str, event_n: int, shot: str = "") -> tuple[str, object, int]:
    return pattern_options(index, look, event_n)[0]


def _raw_rects(module, W, H, style, variant):
    rects: list = []
    texts: list = []
    if isinstance(module, str):
        rects, texts = SPREAD_MODULES[module](W, H, style, variant)
    else:
        for side, key in enumerate(module):
            r, t = PAGE_MODULES[key](side, W, H, style, variant)
            rects += r
            texts += t
    return rects, texts


def _suits(shot: str, rects, W, H, portrait: bool) -> bool:
    """A group needs a wide main frame and a lone portrait a tall one, unless the frame is small."""
    for x, y, w, h, role in rects:
        if role != "hero":
            continue
        if portrait:
            w, h = h, w
        if w * h < 0.25 * W * H:
            continue
        if shot in WIDE_SUBJECT_SHOTS and w / h < 1.1:
            return False
        if shot in TALL_SUBJECT_SHOTS and w / h > 1.05:
            return False
    return True


@lru_cache(maxsize=None)
def chosen_pattern(event: str, look: str, orientation: str, size: str, index: int) -> tuple[str, object, int]:
    from app.template_library.premium_catalog import _chapter

    width, height = canvas_pixels(size, orientation)
    portrait = height > width
    W, H = (height, width) if portrait else (width, height)
    shot = _chapter(event, index)["shot_type"]
    style = dict(LOOK_STYLE[look])
    options = pattern_options(index, look, CONFIRMED_EVENTS.index(event))
    for name, module, variant in options:
        if _suits(shot, _raw_rects(module, W, H, style, variant)[0], W, H, portrait):
            return name, module, variant
    return options[0]


# ---------------------------------------------------------------- spreads


def _taxonomy() -> dict:
    from app.template_library.premium_catalog import load_taxonomy

    return load_taxonomy()


def _chapter_title(key: str) -> str:
    return key.replace("_", " ").title()


def _roman(n: int) -> str:
    out = ""
    for value, mark in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out += mark
            n -= value
    return out


@lru_cache(maxsize=None)
def design_spread(event: str, look: str, orientation: str, size: str, index: int):
    """The index-th template of a cell. A drawing that would repeat an earlier one in
    the same cell is spaced differently until it is its own."""
    from app.template_library.premium_catalog import geometry_signature

    taken = {geometry_signature(design_spread(event, look, orientation, size, i)) for i in range(1, index)}
    for extra in range(12):
        spread = _design_spread(event, look, orientation, size, index, extra)
        if geometry_signature(spread) not in taken:
            return spread
    return spread


def _design_spread(event: str, look: str, orientation: str, size: str, index: int, extra: int = 0, pick: int | None = None):
    from app.template_library.premium_catalog import CatalogSlot, CatalogSpread, _chapter, _treatment

    if not 1 <= index <= TEMPLATES_PER_CELL:
        raise ValueError(f"index must be 1..{TEMPLATES_PER_CELL}")
    width, height = canvas_pixels(size, orientation)
    portrait = height > width
    W, H = (height, width) if portrait else (width, height)
    event_n = CONFIRMED_EVENTS.index(event)
    chapter = _chapter(event, index)
    style = dict(LOOK_STYLE[look])
    if look == "traditional_candid" and chapter["shot_type"] not in FORMAL_SHOTS:
        style.update(frame=False, symmetric=False)
    # A per-event, per-index nudge keeps every drawing its own.
    style["margin"] = style["margin"] * (1.0 + 0.025 * event_n)
    style["gutter"] = style["gutter"] * (1.0 + 0.02 * ((index + event_n) % 4))
    style["spine"] = event_n
    if pick is None:
        name, module, variant = chosen_pattern(event, look, orientation, size, index)
    else:
        name, module, variant = pattern_options(index, look, event_n)[pick]
    # Every repeat of a pattern in this cell gets its own margins, so no two drawings match.
    occ = sum(1 for earlier in range(1, index) if chosen_pattern(event, look, orientation, size, earlier)[0] == name)
    occ += extra
    style["occ"] = occ
    style["margin"] *= 1.0 + 0.035 * occ
    rects, texts = _raw_rects(module, W, H, style, variant)
    if not style["symmetric"] and look == "candid" and isinstance(module, tuple) and variant % 2:
        rects = [(W - x - w, y, w, h, role) for x, y, w, h, role in rects]
        texts = [(k, W - x - w, y, w, h, a) for k, x, y, w, h, a in texts]
    # Hero first, then the rest by area: slot 1 is the chapter's main picture.
    rects.sort(key=lambda r: (r[4] != "hero", -(r[2] * r[3])))
    if not any(r[4] == "hero" for r in rects):
        x, y, w, h, _ = rects[0]
        rects[0] = (x, y, w, h, "hero")
    if portrait:
        rects = [(y, x, h, w, role) for x, y, w, h, role in rects]
        texts = [(k, y, x, h, w, a) for k, x, y, w, h, a in texts]
    required = tuple(chapter["required_roles"])
    optional = tuple(chapter["optional_roles"])
    tags = tuple(chapter["subject_tags"])
    shot = chapter["shot_type"]
    slots = []
    for order, (x, y, w, h, role) in enumerate(rects):
        if role == "hero":
            s_req, s_opt, s_tags, s_shot = required, optional, tags, shot
        elif role == "detail":
            s_req, s_opt, s_tags, s_shot = (), optional[:4], tags, "details_props" if tags else shot
        else:
            s_req, s_opt, s_tags, s_shot = (), optional[:4] or required[:1], (), shot
        if s_shot in {"details_props", "kolam_vilakku", "venue"} and not s_tags:
            s_tags = tags or ("decor",)
        slots.append(
            CatalogSlot(
                slot_name=f"slot-{chapter['chapter']}-{order + 1}",
                x=int(round(x)), y=int(round(y)), w=max(8, int(round(w))), h=max(8, int(round(h))),
                shot_type=s_shot,
                required_roles=s_req,
                optional_roles=s_opt,
                subject_tags=s_tags,
                treatment=_treatment(look, s_shot),
                requirement="required" if role == "hero" else "optional",
                chapter=chapter["chapter"],
                archetype=f"{name}:{role}",
                border=12 if style["frame"] else 0,
            )
        )
    chapters = _taxonomy()["events"][event]["chapters"]
    chapter_no = ((index - 1) % len(chapters)) + 1
    text_blocks = tuple(
        TextBlock(k, int(x), int(y), int(w), int(h), _chapter_title(chapter["chapter"]), f"{EVENT_TITLE[event]} · Chapter {_roman(chapter_no)}", a)
        for k, x, y, w, h, a in texts
    )
    spread = CatalogSpread(event, look, orientation, size, index, name, chapter["chapter"], width, height, tuple(slots))
    object.__setattr__(spread, "texts", text_blocks)
    object.__setattr__(spread, "style", style)
    return spread


# ---------------------------------------------------------------- photographs


@lru_cache(maxsize=1)
def registry() -> tuple[dict, ...]:
    if not REGISTRY.exists():
        return ()
    rows = json.loads(REGISTRY.read_text(encoding="utf-8"))
    return tuple(row for row in rows if not row["problems"] and (SAMPLES / row["file"]).exists())


def _look_ok(row: dict, look: str) -> bool:
    looks = set(row.get("looks") or ())
    if look == "traditional_candid":
        return bool(looks & {"traditional", "candid", "traditional_candid"})
    return look in looks


# Western dress is the wrong subject in a Hindu ritual album, whatever the look.
WESTERN_DRESS = ("tuxedo", "-suit", "blazer", "gen-wt-05-groom")
RITUAL_EVENTS = {"wedding"}


def _wrong_dress(row: dict, event: str) -> bool:
    return event in RITUAL_EVENTS and any(token in row["file"] for token in WESTERN_DRESS)


@lru_cache(maxsize=64)
def pool(event: str, look: str) -> tuple[dict, ...]:
    return tuple(
        row
        for row in registry()
        if event in home_events(row) and _look_ok(row, look) and not _wrong_dress(row, event)
    )


def home_events(row: dict) -> tuple[str, ...]:
    """The same faces never appear in two families' albums: a people photograph belongs to
    its first event only. Decor and details may serve every event they are tagged for."""
    from app.template_library.cast import EVENT_LOCK

    if row.get("file") in EVENT_LOCK:
        return (EVENT_LOCK[row["file"]],)
    events = tuple(row.get("events") or ())
    return events[:1] if row.get("kind") == "people" else events


PEOPLE_SHOTS = {"portrait", "couple_portrait", "group_photo", "candid", "ritual_shot", "cake_cutting", "thaali_tying", "ring_exchange"}


def _accepts(row: dict, event: str, slot) -> bool:
    """Chapter-correct only. The main picture of a people chapter must show people."""
    role = slot.archetype.rsplit(":", 1)[-1]
    if role == "hero" and slot.shot_type in PEOPLE_SHOTS and row.get("kind") != "people":
        return False
    chapters = row.get("chapters", {}).get(event, ())
    if slot.chapter in chapters:
        return True
    return role == "detail" and row.get("kind") == "detail"


def _fold_clear(slot, spread, crop, heads) -> bool:
    if not slot.crosses_fold(spread.width, spread.height):
        return True
    landscape = spread.width >= spread.height
    cx, cy, cw, ch = crop
    if landscape:
        fold = spread.width / 2
        zone = max(FOLD_ZONE * spread.width, FOLD_SLOT_SHARE * slot.w)
        lo, hi = fold - zone, fold + zone
        for head in heads:
            a = slot.x + (head.left - cx) / cw * slot.w
            b = slot.x + (head.right - cx) / cw * slot.w
            if a < hi and b > lo:
                return False
    else:
        fold = spread.height / 2
        zone = max(FOLD_ZONE * spread.height, FOLD_SLOT_SHARE * slot.h)
        lo, hi = fold - zone, fold + zone
        for head in heads:
            a = slot.y + (head.top - cy) / ch * slot.h
            b = slot.y + (head.chin - cy) / ch * slot.h
            if a < hi and b > lo:
                return False
    return True


# A spread's dominant frame shows the whole group; a small frame may hold part of it.
SUBSET_MAX_SHARE = 0.25


def subset_allowed(slot, spread) -> bool:
    return slot.w * slot.h < SUBSET_MAX_SHARE * spread.width * spread.height



PERSON_MASKS = ROOT / "fixtures" / "spread_library" / "person_masks.npz"
# Share of the head-and-shoulders band a window edge may run through a person: almost none.
EDGE_PERSON_SHARE = 0.12


@lru_cache(maxsize=1)
def _mask_store():
    if not PERSON_MASKS.exists():
        return None
    import numpy as np

    return np.load(PERSON_MASKS)


@lru_cache(maxsize=64)
def person_mask(file: str):
    """The stored person mask (rows x cols of bool) for a photograph, or None."""
    import numpy as np

    store = _mask_store()
    if store is None or f"{file}|bits" not in store.files:
        return None
    shape = tuple(int(v) for v in store[f"{file}|shape"])
    return np.unpackbits(store[f"{file}|bits"])[: shape[0] * shape[1]].reshape(shape).astype(bool)


# A person fragment touching a window edge is fine only when the person is whole in the
# window or entirely outside it. A fragment smaller than this share of the window is ignored
# (mask noise, a blur of fabric); anything bigger must go.
FRAGMENT_AREA_SHARE = 0.03
FRAGMENT_EDGE_SHARE = 0.06
# Where a standing or seated person may be cut at the bottom edge, in face heights below the
# chin: waist to mid-thigh. Chest and shoulders are too high; knees and shins too low.
BOTTOM_CUT_FROM = 2.3
BOTTOM_CUT_TO = 4.9
EDGE_MARGIN_SHARE = 0.015
# Half the width of a person's shoulders-to-elbows, in face widths from the face centre.
BODY_HALF_WIDTH = 1.8


def _person_fragments(mask, x0, y0, x1, y1):
    """Pieces of people inside the window that run on past one of its edges.
    Yields (edge, area_share, touch_share, sub_mask_bool, label_image, label_id, y1)."""
    import cv2
    import numpy as np

    rows_n, cols_n = mask.shape
    sub = mask[y0:y1, x0:x1].astype(np.uint8)
    n, labels = cv2.connectedComponents(sub, connectivity=8)
    if n <= 1:
        return
    win_area = sub.shape[0] * sub.shape[1]
    margin_x = max(2, round(EDGE_MARGIN_SHARE * cols_n))
    margin_y = max(2, round(EDGE_MARGIN_SHARE * rows_n))
    sides = {
        "left": (x0 > margin_x, labels[:, :2], mask[max(0, y0 - 1):y1 + 1, x0 - 1] if x0 > 0 else None),
        "right": (cols_n - x1 > margin_x, labels[:, -2:], mask[max(0, y0 - 1):y1 + 1, x1] if x1 < cols_n else None),
        "top": (y0 > margin_y, labels[:2, :], mask[y0 - 1, max(0, x0 - 1):x1 + 1] if y0 > 0 else None),
        "bottom": (rows_n - y1 > margin_y, labels[-2:, :], mask[y1, max(0, x0 - 1):x1 + 1] if y1 < rows_n else None),
    }
    for edge, (interior, strip, beyond) in sides.items():
        if not interior or beyond is None or not beyond.any():
            continue
        length = sub.shape[0] if edge in ("left", "right") else sub.shape[1]
        for lab in set(int(v) for v in np.unique(strip)) - {0}:
            part = labels == lab
            if edge == "left":
                touch, runs_on = part[:, 0].sum(), mask[y0:y1, x0 - 1][part[:, 0]].any()
            elif edge == "right":
                touch, runs_on = part[:, -1].sum(), mask[y0:y1, x1][part[:, -1]].any()
            elif edge == "top":
                touch, runs_on = part[0, :].sum(), mask[y0 - 1, x0:x1][part[0, :]].any()
            else:
                touch, runs_on = part[-1, :].sum(), mask[y1, x0:x1][part[-1, :]].any()
            if not runs_on:
                continue
            yield edge, part.sum() / win_area, touch / length, part


def edge_cuts_person(row: dict, crop, heads) -> bool:
    """True when a window edge leaves a visible person fragment: any person (face found or
    not) running through a side or top edge, or through the bottom edge anywhere but between
    waist and mid-thigh, when the visible piece is more than a few percent of the frame."""
    if row.get("kind") != "people":
        return False
    mask = person_mask(row["file"])
    if mask is None:
        return False
    import numpy as np

    rows_n, cols_n = mask.shape
    sx, sy = cols_n / row["width"], rows_n / row["height"]
    cx, cy, cw, ch = crop
    x0, x1 = int(round(cx * sx)), int(min(cols_n, round((cx + cw) * sx)))
    y0, y1 = int(round(cy * sy)), int(min(rows_n, round((cy + ch) * sy)))
    if x1 - x0 < 6 or y1 - y0 < 6:
        return False
    for edge, area, touch, part in _person_fragments(mask, x0, y0, x1, y1):
        if area < FRAGMENT_AREA_SHARE and touch < FRAGMENT_EDGE_SHARE:
            continue
        if edge != "bottom":
            return True
        # Bottom cut: only a face-bearing figure cut between waist and mid-thigh is fine.
        faces = []
        for h in heads:
            fx, fy = int((h.fx + h.fw / 2) * sx) - x0, int((h.chin - 0.3 * h.fh) * sy) - y0
            if 0 <= fy < part.shape[0] and 0 <= fx < part.shape[1] and part[fy, fx]:
                faces.append(h)
        if not faces:
            return True
        # Touching columns that belong to nobody with a found face are a faceless person
        # (bowed head, turned away): cut through the body, so the window must go.
        touched = part[-1, :]
        owned = np.zeros_like(touched)
        for h in heads:
            lo = int((h.fx + h.fw / 2 - BODY_HALF_WIDTH * h.fw) * sx) - x0
            hi = int((h.fx + h.fw / 2 + BODY_HALF_WIDTH * h.fw) * sx) - x0 + 1
            owned[max(0, lo):max(0, hi)] = True
        if (touched & ~owned).sum() / part.shape[1] >= FRAGMENT_EDGE_SHARE:
            return True
        biggest = max(h.fh for h in faces)
        for h in faces:
            if h.fh < 0.6 * biggest:
                continue
            ratio = (cy + ch - h.chin) / max(1.0, h.fh)
            if not BOTTOM_CUT_FROM <= ratio <= BOTTOM_CUT_TO:
                return True
    # Legacy rules: a side edge through anyone's head-and-shoulders band.
    if heads:
        top = min(h.top for h in heads)
        bottom = max(h.chin + 0.8 * h.fh for h in heads)
        b0, b1 = max(y0, int(top * sy)), min(y1, int(round(bottom * sy)))
    else:
        b0, b1 = y0, y1
    if b1 - b0 >= 3:
        for col in (x0 + 1, x1 - 2):
            if mask[b0:b1, col].mean() > EDGE_PERSON_SHARE:
                return True
    top_row = mask[y0 + 1, x0:x1]
    return bool(top_row.sum() >= 2 and top_row.mean() > 0.02)


def fit(row: dict, slot, spread, zoom: float) -> Placed | None:
    """A head-safe window for this slot, or None. Never stretched, never centre-cut."""
    heads = [Head.from_list(h) for h in row["heads"]]
    if row.get("kind") == "people" and not heads:
        return None
    aspect = slot.w / max(1, slot.h)
    preview_w = slot.w / max(spread.width, spread.height) * PREVIEW_LONG_SIDE
    subset = subset_allowed(slot, spread) and row.get("kind") == "people"
    for z in (zoom, 1.0, 0.9, 0.78, 0.66):
        crop = head_safe_crop(
            row["width"], row["height"], heads, aspect, z,
            tuple(row.get("content_box") or (0, 0, row["width"], row["height"])), allow_subset=subset,
        )
        if crop is None:
            continue
        if not _fold_clear(slot, spread, crop, heads):
            shifted = _shift_off_fold(row, slot, spread, crop, heads)
            if shifted is None:
                continue
            crop = shifted
        upscale = preview_w / max(1, crop[2])
        if upscale > MAX_PREVIEW_UPSCALE:
            continue
        report = window_report(crop, heads) if heads else {"headroom_face": None, "problems": []}
        if crop_problems(crop, heads, subset):
            continue
        if edge_cuts_person(row, crop, heads):
            crop = _slide_off_people(row, slot, spread, crop, heads, subset)
            if crop is None:
                continue
            upscale = preview_w / max(1, crop[2])
            report = window_report(crop, heads) if heads else report
        return Placed(row["file"], crop, report["headroom_face"], round(upscale, 2))
    return None


def _slide_off_people(row, slot, spread, crop, heads, subset):
    """The nearest same-size window, slid sideways or down/up inside the photograph, whose edges
    leave no person fragment and which keeps every head rule and the fold clear."""
    cx, cy, cw, ch = crop
    bx, by, bw, bh = row.get("content_box") or (0, 0, row["width"], row["height"])
    for step in range(1, 21):
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
            nx = cx + dx * step * cw * 0.025
            ny = cy + dy * step * ch * 0.025
            if nx < bx or ny < by or nx + cw > bx + bw or ny + ch > by + bh:
                continue
            moved = (int(nx), int(ny), cw, ch)
            if crop_problems(moved, heads, subset) or edge_cuts_person(row, moved, heads):
                continue
            if not _fold_clear(slot, spread, moved, heads):
                continue
            return moved
    return None


def _shift_off_fold(row, slot, spread, crop, heads):
    cx, cy, cw, ch = crop
    bx, _by, bw, _bh = row.get("content_box") or (0, 0, row["width"], row["height"])
    for step in range(1, 13):
        for sign in (1, -1):
            nx = cx + sign * step * cw * 0.04
            if nx < bx or nx + cw > bx + bw:
                continue
            moved = (int(nx), cy, cw, ch)
            if window_report(moved, heads)["problems"]:
                continue
            if _fold_clear(slot, spread, moved, heads):
                return moved
    return None


def _candidates(rows, event, slot, spread, zoom, used, thrifty: bool = False):
    found = []
    for row in rows:
        if row["file"] in used or not _accepts(row, event, slot):
            continue
        placed = fit(row, slot, spread, zoom)
        if placed is None:
            continue
        exact = slot.chapter in row.get("chapters", {}).get(event, ())
        aspect_gap = abs((row["width"] / row["height"]) - slot.w / max(1, slot.h))
        # Smallest photograph that is still sharp enough first: big ones are kept for big frames.
        # Thrifty: the smallest photograph that is still sharp enough, keeping big ones for big frames.
        thrift = -min(placed.upscale, 1.6) if thrifty else 0
        found.append((0 if exact else 1, placed.upscale > (1.6 if thrifty else 1.25), thrift, aspect_gap, row["file"], placed))
    found.sort(key=lambda item: item[:5])
    return [item[5] for item in found[:8]]


def _fill_spread(spread, rows, used: set[str], zoom: float, thrifty: bool = False):
    order = sorted(range(len(spread.slots)), key=lambda i: (i != 0, -(spread.slots[i].w * spread.slots[i].h)))
    chosen: dict[int, Placed] = {}

    def search(k: int, taken: set[str]) -> bool:
        if k == len(order):
            return True
        i = order[k]
        for placed in _candidates(rows, spread.event, spread.slots[i], spread, zoom, used | taken, thrifty):
            chosen[i] = placed
            if search(k + 1, taken | {placed.file}):
                return True
        chosen.pop(i, None)
        return False

    if search(0, set()):
        return [chosen[i] for i in range(len(spread.slots))], None
    missing = len(spread.slots) - len(chosen)
    return [None] * len(spread.slots), f"manual review: needs {len(spread.slots)} unused {spread.chapter.replace('_', ' ')} photographs with whole heads for this layout"


@lru_cache(maxsize=512)
def fill_cell(event: str, look: str, orientation: str, size: str) -> Cell:
    """Fill a cell with no photo used twice. A few fill orders are tried and the one that
    completes the most spreads is kept; the rest are flagged for manual review."""
    spreads = [design_spread(event, look, orientation, size, i) for i in range(1, TEMPLATES_PER_CELL + 1)]
    rows = pool(event, look)
    zoom = LOOK_STYLE[look]["zoom"]

    def scarcity(spread) -> int:
        hero = spread.slots[0]
        return sum(1 for row in rows if _accepts(row, event, hero) and fit(row, hero, spread, zoom) is not None)

    scarce = {spread.index: min(scarcity(spread), 6) for spread in spreads} if rows else {}
    orders = (
        lambda s: (len(s.slots), s.index),  # lightest layouts first
        lambda s: (scarce.get(s.index, 0), len(s.slots), s.index),  # scarcest main frame first
    )
    best = None
    for order in orders:
        for thrifty in (False, True):
            used: set[str] = set()
            pages: dict[int, Page] = {}
            for spread in sorted(spreads, key=order):
                placed, review = _fill_spread(spread, rows, used, zoom, thrifty)
                if review is None:
                    used.update(p.file for p in placed)
                pages[spread.index] = Page(spread, placed, review)
            cell = Cell(event, look, orientation, size, [pages[i] for i in range(1, TEMPLATES_PER_CELL + 1)])
            if best is None or cell.filled > best.filled:
                best = cell
            if not rows:
                return best
    return _relayout_short_pages(best, rows, zoom)


def _relayout_short_pages(cell: Cell, rows, zoom: float) -> Cell:
    """A page whose windows the photographs cannot fill without cutting someone gets
    another layout of the same rhythm (hero, quiet, busy) instead of a bad crop."""
    from app.template_library.premium_catalog import geometry_signature

    used = {p.file for page in cell.pages if page.review is None for p in page.placed}
    taken = {geometry_signature(page.spread) for page in cell.pages}
    event_n = CONFIRMED_EVENTS.index(cell.event)
    for n, page in enumerate(cell.pages):
        if page.review is None:
            continue
        index = page.spread.index
        current = chosen_pattern(cell.event, cell.look, cell.orientation, cell.size, index)[0]
        options = pattern_options(index, cell.look, event_n)
        for pick, (name, _module, _variant) in enumerate(options):
            if name == current:
                continue
            for extra in range(6):
                spread = _design_spread(cell.event, cell.look, cell.orientation, cell.size, index, extra, pick)
                if geometry_signature(spread) not in taken:
                    break
            else:
                continue
            placed, review = _fill_spread(spread, rows, used, zoom, True)
            if review is None:
                used.update(p.file for p in placed)
                taken.add(geometry_signature(spread))
                cell.pages[n] = Page(spread, placed, None)
                break
    return cell
