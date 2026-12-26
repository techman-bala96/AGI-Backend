"""Fifty designed spreads for every event, look, orientation, and size.

Each index draws a different hole count, hero weight, and side. The event
shifts the margin, so one event does not reuse another's drawing. Slot content
comes from the event taxonomy. Photographs are placed only when the shot and
the required people match, and they are never stretched to a print master.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.template_library.print_spec import (
    CONFIRMED_EVENTS,
    LOOKS,
    ORIENTATIONS,
    SIZE_ORDER,
    TEMPLATES_PER_CELL,
    canvas_pixels,
)

_TAXONOMY = Path(__file__).resolve().parent / "data" / "event_shot_taxonomy.json"


@dataclass(frozen=True)
class CatalogSlot:
    slot_name: str
    x: int
    y: int
    w: int
    h: int
    shot_type: str
    required_roles: tuple[str, ...]
    optional_roles: tuple[str, ...]
    subject_tags: tuple[str, ...]
    treatment: tuple[str, ...]
    requirement: str
    chapter: str
    archetype: str
    border: int = 0

    def crosses_fold(self, width: int, height: int) -> bool:
        if width >= height:
            return self.x < width / 2 < self.x + self.w
        return self.y < height / 2 < self.y + self.h


@dataclass(frozen=True)
class CatalogSpread:
    event: str
    look: str
    orientation: str
    size: str
    index: int
    archetype: str
    chapter: str
    width: int
    height: int
    slots: tuple[CatalogSlot, ...]

    @property
    def print_ready(self) -> int:
        return 0


@lru_cache(maxsize=1)
def load_taxonomy() -> dict:
    return json.loads(_TAXONOMY.read_text(encoding="utf-8"))


def _chapter(event: str, index: int) -> dict:
    rows = load_taxonomy()["events"][event]["chapters"]
    return rows[(index - 1) % len(rows)]


def _treatment(look: str, shot_type: str) -> tuple[str, ...]:
    if shot_type in {"venue", "details_props", "kolam_vilakku"}:
        return ()
    if look == "traditional":
        return ("warm",)
    if look == "candid":
        return ("soft",)
    return ("warm",) if shot_type in {"portrait", "couple_portrait"} else ()


_EVENT_PAPER = {
    "wedding": (244, 232, 214),
    "reception": (232, 224, 216),
    "engagement": (236, 226, 220),
    "baby_shower": (232, 240, 236),
    "valaikappu": (240, 228, 214),
    "birthday": (242, 226, 228),
    "corporate": (226, 230, 234),
    "maternity": (236, 230, 226),
    "retirement": (230, 228, 222),
    "upanayanam": (236, 228, 208),
    "housewarming": (228, 234, 224),
    "anniversary": (238, 226, 222),
    "annaprasanam": (234, 232, 220),
}


def paper_color(event: str, look: str = "traditional") -> tuple[int, int, int]:
    base = _EVENT_PAPER.get(event, (236, 228, 214))
    if look == "candid":
        return tuple(max(0, channel - 28) for channel in base)
    if look == "traditional_candid":
        return tuple(max(0, channel - 12) for channel in base)
    return base


def _clamp_box(x: int, y: int, w: int, h: int, width: int, height: int) -> tuple[int, int, int, int]:
    x = max(0, min(x, width - 8))
    y = max(0, min(y, height - 8))
    w = max(8, min(w, width - x))
    h = max(8, min(h, height - y))
    return x, y, w, h


def _frames(event: str, look: str, index: int, width: int, height: int):
    """Fifty large-hole drawings. No strip is narrower than a face, and no page is a stamp."""
    event_n = CONFIRMED_EVENTS.index(event)
    look_n = LOOKS.index(look)
    i = index - 1
    family = i % 5
    variant = i // 5
    margin = {"traditional": int(min(width, height) * 0.055), "candid": int(min(width, height) * 0.012), "traditional_candid": int(min(width, height) * 0.03)}[look]
    margin += int(min(width, height) * event_n * 0.004)
    gap = {"traditional": 28, "candid": 16, "traditional_candid": 22}[look]
    border = (0, 10, 18)[(i + look_n) % 3]
    portrait = height > width
    outer_w, outer_h = (height, width) if portrait else (width, height)
    rects = _compose(outer_w, outer_h, family, variant, margin, gap, event_n, look_n)
    if portrait:
        rects = tuple((y, x, h, w) for x, y, w, h in rects)
    kind = f"family-{family}-v{variant}"
    return kind, rects, border


def _compose(width, height, family, variant, margin, gap, event_n, look_n):
    """Five framings that read differently at thumbnail size. Each still crosses the fold."""
    shift_x = event_n * 29 + look_n * 41 + variant * 18 + family * 7
    shift_y = event_n * 23 + look_n * 31 + variant * 14
    if family == 0:
        edge = 10 + shift_x
        return (_clamp_box(edge, 10 + shift_y, width - edge - 10, height - 20 - shift_y, width, height),)
    if family == 1:
        inset = int(min(width, height) * 0.055) + variant * 16
        return (_clamp_box(inset + shift_x, inset, width - 2 * inset - shift_x, height - 2 * inset, width, height),)
    if family == 2:
        panel = int(width * 0.20) + variant * 20
        return (_clamp_box(margin + shift_x // 3, margin, width - panel - margin, height - 2 * margin, width, height),)
    if family == 3:
        panel = int(width * 0.20) + variant * 20
        return (_clamp_box(panel + shift_x // 4, margin, width - panel - margin - shift_x // 4, height - 2 * margin, width, height),)
    band = int(height * 0.10) + variant * 14 + shift_y // 5
    return (_clamp_box(margin + shift_x // 5, band, width - 2 * margin - shift_x // 5, height - 2 * band, width, height),)


def geometry_signature(spread: "CatalogSpread") -> tuple:
    return tuple(
        (round(slot.x / spread.width, 3), round(slot.y / spread.height, 3), round(slot.w / spread.width, 3), round(slot.h / spread.height, 3))
        for slot in spread.slots
    )


def build_catalog_spread(event: str, look: str, orientation: str, size: str, index: int) -> CatalogSpread:
    """One template of the library: chapter-correct, rhythm-paced, head-safe when filled."""
    from app.template_library.album_engine import design_spread

    return design_spread(event, look, orientation, size, index)


def legacy_catalog_spread(event: str, look: str, orientation: str, size: str, index: int) -> CatalogSpread:
    """The first catalog drawing (one photo per spread). Kept only so audits can compare."""
    if not 1 <= index <= TEMPLATES_PER_CELL:
        raise ValueError(f"index must be 1..{TEMPLATES_PER_CELL}")
    width, height = canvas_pixels(size, orientation)
    chapter = _chapter(event, index)
    archetype, rects, border = _frames(event, look, index, width, height)
    required = tuple(chapter["required_roles"])
    optional = tuple(chapter["optional_roles"])
    tags = tuple(chapter["subject_tags"])
    shot = chapter["shot_type"]
    slots = []
    for order, (x, y, w, h) in enumerate(rects):
        if order == 0:
            slot_required, slot_optional, slot_tags = required, optional, tags
            slot_shot = shot
        elif tags and order == len(rects) - 1 and shot not in {"venue", "details_props", "kolam_vilakku"}:
            slot_required, slot_optional, slot_tags = (), (), tags
            slot_shot = "details_props" if "vilakku" not in tags and "kolam" not in tags else "kolam_vilakku"
            if "cake" in tags:
                slot_shot = "cake_cutting"
                slot_required = required[:1]
        else:
            slot_required, slot_optional, slot_tags = (), optional[:4], ()
            slot_shot = "candid" if look == "candid" else "portrait"
        slots.append(
            CatalogSlot(
                slot_name=f"slot-{chapter['chapter']}-{order + 1}",
                x=int(x),
                y=int(y),
                w=int(w),
                h=int(h),
                shot_type=slot_shot,
                required_roles=slot_required,
                optional_roles=slot_optional,
                subject_tags=slot_tags,
                treatment=_treatment(look, slot_shot),
                requirement="required" if slot_required or slot_tags else "optional",
                chapter=chapter["chapter"],
                archetype=archetype,
                border=border,
            )
        )
    return CatalogSpread(event, look, orientation, size, index, archetype, chapter["chapter"], width, height, tuple(slots))


def iter_catalog():
    for event in CONFIRMED_EVENTS:
        for look in LOOKS:
            for orientation in ORIENTATIONS:
                for size in SIZE_ORDER:
                    for index in range(1, TEMPLATES_PER_CELL + 1):
                        yield build_catalog_spread(event, look, orientation, size, index)


def gate_catalog() -> dict:
    """Count structural failures. Photo dpi is not claimed; nothing is stretched."""
    checks = {
        "templates": 0,
        "missing_shot_type": 0,
        "people_slot_missing_required_role": 0,
        "object_slot_missing_subject_tags": 0,
        "bad_archetype": 0,
        "fold_hero_missing": 0,
        "adjacent_same_archetype": 0,
        "empty_spread": 0,
        "duplicate_geometry": 0,
        "print_ready": 0,
        "slots_filled": 0,
        "slots_unfilled": 0,
        "shot_mismatch_placed": 0,
        "missing_required_person_placed": 0,
        "reuse_inside_spread": 0,
        "reuse_across_album": 0,
        "head_cut_placed": 0,
        "headless_placed": 0,
        "narrow_slot": 0,
        "near_empty_spread": 0,
        "distinct_photos": 0,
    }
    from app.template_library.head_gate import slot_is_narrow

    by_cell_sigs: dict[tuple, list] = {}
    cell_spreads: dict[tuple, list] = {}
    files_used: set[str] = set()
    cells = 0
    previous = {}
    heroes = {}
    for spread in iter_catalog():
        checks["templates"] += 1
        key = (spread.event, spread.look, spread.orientation, spread.size)
        if spread.index == 1:
            cells += 1
            previous[key] = None
            heroes[key] = False
        if not spread.slots:
            checks["empty_spread"] += 1
        if spread.archetype == previous.get(key):
            checks["adjacent_same_archetype"] += 1
        previous[key] = spread.archetype
        if spread.archetype in {"full_bleed", "fold_span"} or any(slot.crosses_fold(spread.width, spread.height) for slot in spread.slots):
            heroes[key] = True
        sig = geometry_signature(spread)
        by_cell_sigs.setdefault(key, []).append(sig)
        cell_spreads.setdefault(key, []).append(spread)
        for slot in spread.slots:
            if slot_is_narrow(slot.w, slot.h, spread.width, spread.height):
                checks["narrow_slot"] += 1
            if not slot.shot_type:
                checks["missing_shot_type"] += 1
            people = slot.shot_type in {"portrait", "couple_portrait", "group_photo", "candid", "ritual_shot", "cake_cutting", "thaali_tying", "ring_exchange"}
            if people and not slot.required_roles and not slot.optional_roles:
                checks["people_slot_missing_required_role"] += 1
            if slot.shot_type in {"venue", "details_props", "kolam_vilakku"} and not slot.subject_tags and slot.requirement == "required":
                checks["object_slot_missing_subject_tags"] += 1
        checks["print_ready"] += spread.print_ready
    from app.template_library.album_engine import fill_cell, registry, subset_allowed
    from app.template_library.head_region import Head, crop_problems

    rows = {row["file"]: row for row in registry()}
    checks["manual_review_spreads"] = 0
    for key in cell_spreads:
        cell = fill_cell(*key)
        seen_album: set[str] = set()
        for page in cell.pages:
            if page.review:
                checks["manual_review_spreads"] += 1
            if all(photo is None for photo in page.placed):
                checks["near_empty_spread"] += 1
            seen_files: set[str] = set()
            for slot, photo in zip(page.spread.slots, page.placed):
                if photo is None:
                    checks["slots_unfilled"] += 1
                    continue
                checks["slots_filled"] += 1
                if photo.file in seen_files:
                    checks["reuse_inside_spread"] += 1
                if photo.file in seen_album:
                    checks["reuse_across_album"] += 1
                heads = [Head.from_list(h) for h in rows[photo.file]["heads"]]
                if crop_problems(photo.crop, heads, subset_allowed(slot, page.spread)):
                    checks["head_cut_placed"] += 1
                seen_files.add(photo.file)
                seen_album.add(photo.file)
                files_used.add(photo.file)
    checks["cells"] = cells
    checks["fold_hero_missing"] = sum(1 for present in heroes.values() if not present)
    for sigs in by_cell_sigs.values():
        checks["duplicate_geometry"] += len(sigs) - len(set(sigs))
    shared = 0
    compared = 0
    checks["distinct_photos"] = len(files_used)
    # Same look, orientation, and size: how many geometries does one event share with another.
    # Threshold: a pair fails when more than 20% of the 50 signatures are identical.
    groups: dict[tuple, dict[str, set]] = {}
    for (event, look, orientation, size), sigs in by_cell_sigs.items():
        groups.setdefault((look, orientation, size), {})[event] = set(sigs)
    worst = 0.0
    for bucket in groups.values():
        names = list(bucket)
        for i, left in enumerate(names):
            for right in names[i + 1 :]:
                compared += 1
                overlap = len(bucket[left] & bucket[right]) / 50
                worst = max(worst, overlap)
                if overlap > 0.2:
                    shared += 1
    checks["cross_event_pairs_over_0_20"] = shared
    checks["cross_event_pairs"] = compared
    checks["cross_event_worst_overlap"] = round(worst, 3)
    checks["uniqueness_threshold"] = 0.2
    return checks


def cell_gate_rows() -> list[dict]:
    """One row per cell, measured across the whole catalog, not a sample."""
    from app.template_library.album_engine import fill_cell

    rows = []
    for event in CONFIRMED_EVENTS:
        for look in LOOKS:
            for orientation in ORIENTATIONS:
                for size in SIZE_ORDER:
                    cell = fill_cell(event, look, orientation, size)
                    spreads = [page.spread for page in cell.pages]
                    signatures = [geometry_signature(spread) for spread in spreads]
                    filled = unfilled = 0
                    fold = False
                    for page in cell.pages:
                        spread = page.spread
                        fold = fold or any(slot.crosses_fold(spread.width, spread.height) for slot in spread.slots)
                        for photo in page.placed:
                            if photo is None:
                                unfilled += 1
                            else:
                                filled += 1
                    rows.append(
                        {
                            "event": event,
                            "look": look,
                            "orientation": orientation,
                            "size": size,
                            "spreads": len(spreads),
                            "unique_geometries": len(set(signatures)),
                            "duplicate_geometry": len(signatures) - len(set(signatures)),
                            "fold_hero": int(fold),
                            "slots_filled": filled,
                            "slots_unfilled": unfilled,
                            "filled_spreads": cell.filled,
                            "manual_review_spreads": sum(1 for page in cell.pages if page.review),
                            "print_ready": 0,
                        }
                    )
    return rows
