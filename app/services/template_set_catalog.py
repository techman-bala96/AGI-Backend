"""Locked print categories for admin template sets.

The list matches the built-in spread library: 13 events, 3 looks, 2 orientations,
and the 300 dpi sheet sizes. Nothing here names a particular photograph.
"""
from __future__ import annotations

PRINT_DPI = 300

PAGE_SIZES: dict[str, tuple[int, int]] = {
    "12x24": (12, 24),
    "12x30": (12, 30),
    "12x36": (12, 36),
    "15x28": (15, 28),
}

LOCKED_EVENTS: tuple[str, ...] = (
    "wedding",
    "reception",
    "engagement",
    "baby_shower",
    "valaikappu",
    "birthday",
    "corporate",
    "maternity",
    "retirement",
    "upanayanam",
    "housewarming",
    "anniversary",
    "annaprasanam",
)
LOOKS: tuple[str, ...] = ("traditional", "candid", "traditional_candid")
ORIENTATIONS: tuple[str, ...] = ("landscape", "portrait")


class CategoryError(ValueError):
    pass


def normalize_look(value: str | None) -> str:
    compact = (
        (value or "")
        .strip()
        .lower()
        .replace(" ", "")
        .replace("+", "")
        .replace("_", "")
        .replace("-", "")
        .replace("&", "")
    )
    if compact in {"traditionalcandid", "traditionalandcandid", "both"}:
        return "traditional_candid"
    if compact in {"candid", "candy"}:
        return "candid"
    if compact == "traditional":
        return "traditional"
    raise CategoryError(f"look must be one of {', '.join(LOOKS)}")


def normalize_orientation(value: str | None) -> str:
    text = (value or "").strip().lower()
    if text in {"landscape", "l"}:
        return "landscape"
    if text in {"portrait", "p"}:
        return "portrait"
    raise CategoryError("orientation must be landscape or portrait")


def normalize_event(value: str | None) -> str:
    text = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if text not in LOCKED_EVENTS:
        raise CategoryError(f"event must be one of the {len(LOCKED_EVENTS)} locked events")
    return text


def normalize_size(value: str | None) -> str:
    text = (value or "").strip().lower().replace(" ", "")
    if text not in PAGE_SIZES:
        raise CategoryError(f"size must be one of {', '.join(PAGE_SIZES)}")
    return text


def canvas_pixels(sheet_size: str, orientation: str) -> tuple[int, int]:
    short_in, long_in = PAGE_SIZES[sheet_size]
    long_px = long_in * PRINT_DPI
    short_px = short_in * PRINT_DPI
    if orientation == "landscape":
        return long_px, short_px
    return short_px, long_px


def parse_category(*, event: str, look: str, orientation: str, size: str) -> dict[str, str]:
    return {
        "event": normalize_event(event),
        "look": normalize_look(look),
        "orientation": normalize_orientation(orientation),
        "size": normalize_size(size),
    }


def normalize_categories(values) -> list[str]:
    """Event sub-categories as clean lowercase slugs, de-duplicated, order kept."""
    if values is None:
        return []
    if isinstance(values, str):
        text = values.strip()
        if text.startswith("["):
            import json

            try:
                values = json.loads(text)
            except ValueError:
                values = text.strip("[]").split(",")
        else:
            values = text.split(",")
    out: list[str] = []
    for item in values:
        slug = "_".join(str(item or "").strip().lower().replace("-", " ").replace("_", " ").split())
        if slug and slug not in out and len(slug) <= 40:
            out.append(slug)
    return out[:24]
