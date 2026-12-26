"""Print sizes for Album Generation Intelligence spread templates.

The Drive pack's real file is labeled ``15x28`` and measures **8400×4500 px**.
At 300 dpi that is a **28 inch × 15 inch** landscape spread (long side × short
side). Every other size below uses the same rule: the catalog label is
``{short}x{long}`` in inches, landscape pixels are ``long×short``, and the
portrait variant swaps the axes. These are trim canvases, matching the Drive
files (slots sit inside the canvas; there is no extra bleed slab).

All library spreads are 300 dpi, 16-bit RGB, with an Adobe RGB (1998) print-path
ICC profile (primaries and gamma; not Adobe's redistributable profile binary).
"""
from __future__ import annotations

PRINT_DPI = 300
BIT_DEPTH = 16
COLOR_MODE = "RGB"
TEMPLATES_PER_CELL = 50

# short_in, long_in. Landscape width is the long side.
PAGE_SIZES: dict[str, tuple[int, int]] = {
    "12x24": (12, 24),
    "12x30": (12, 30),
    "12x36": (12, 36),
    "15x28": (15, 28),
}

SIZE_ORDER: tuple[str, ...] = ("12x24", "12x30", "12x36", "15x28")
ORIENTATIONS: tuple[str, ...] = ("portrait", "landscape")
LOOKS: tuple[str, ...] = ("traditional", "candid", "traditional_candid")
LOOK_LABELS: dict[str, str] = {
    "traditional": "Traditional",
    "candid": "Candid",
    "traditional_candid": "Traditional + Candid",
}

CONFIRMED_EVENTS: tuple[str, ...] = (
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


def canvas_pixels(sheet_size: str, orientation: str) -> tuple[int, int]:
    """Return ``(width, height)`` at 300 dpi for a catalog size and orientation."""
    if sheet_size not in PAGE_SIZES:
        raise KeyError(f"Unknown sheet size: {sheet_size}")
    short_in, long_in = PAGE_SIZES[sheet_size]
    short_px = short_in * PRINT_DPI
    long_px = long_in * PRINT_DPI
    if orientation == "landscape":
        return long_px, short_px
    if orientation == "portrait":
        return short_px, long_px
    raise KeyError(f"Unknown orientation: {orientation}")


def normalize_orientation(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    key = str(value).strip().lower()
    if key in {"portrait", "landscape"}:
        return key
    if key.startswith("port"):
        return "portrait"
    if key.startswith("land"):
        return "landscape"
    raise ValueError("orientation must be portrait or landscape")


def normalize_sheet_size(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    key = str(value).strip().lower().replace("×", "x").replace(" ", "")
    if key not in PAGE_SIZES:
        raise ValueError(
            "sheet_size must be one of " + ", ".join(SIZE_ORDER)
        )
    return key


def normalize_look(value: str | None) -> str | None:
    """Map a Gambit look to ``traditional`` | ``candid`` | ``traditional_candid``.

    ``candy`` is the deprecated alias of Candid. ``both`` is the deprecated
    alias of Traditional + Candid.
    """
    if value is None or not str(value).strip():
        return None
    compact = (
        str(value)
        .strip()
        .lower()
        .replace(" ", "")
        .replace("+", "")
        .replace("-", "")
        .replace("_", "")
        .replace("&", "")
    )
    aliases = {
        "traditional": "traditional",
        "candid": "candid",
        "candy": "candid",
        "traditionalcandid": "traditional_candid",
        "traditionalandcandid": "traditional_candid",
        "both": "traditional_candid",
    }
    if compact not in aliases:
        raise ValueError(
            "style_family must be traditional, candid, or traditional_candid "
            "(Traditional + Candid)"
        )
    return aliases[compact]


def infer_look_from_style_type(style_type: str | None) -> str | None:
    if not style_type:
        return None
    try:
        return normalize_look(style_type)
    except ValueError:
        lowered = style_type.lower()
        has_trad = "traditional" in lowered
        has_cand = "candid" in lowered or "candy" in lowered
        if has_trad and has_cand:
            return "traditional_candid"
        if has_cand:
            return "candid"
        if has_trad:
            return "traditional"
        return None
