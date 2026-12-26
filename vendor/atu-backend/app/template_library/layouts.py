"""Spread layout recipes used by Indian album printers (Karizma/Canvera-style)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SlotFrame:
    """Normalized frame on a landscape spread (0–1)."""

    name_suffix: str
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class LayoutRecipe:
    key: str
    label: str
    frames: tuple[SlotFrame, ...]


# Common open-spread layouts (12×36 / 12×30 landscape).
LAYOUTS: dict[str, LayoutRecipe] = {
    "hero_full": LayoutRecipe(
        key="hero_full",
        label="Full-bleed hero",
        frames=(SlotFrame("hero", 0.03, 0.05, 0.94, 0.90),),
    ),
    "hero_left_stack": LayoutRecipe(
        key="hero_left_stack",
        label="Hero left + stack right",
        frames=(
            SlotFrame("hero", 0.03, 0.05, 0.55, 0.90),
            SlotFrame("a", 0.61, 0.05, 0.36, 0.43),
            SlotFrame("b", 0.61, 0.52, 0.36, 0.43),
        ),
    ),
    "triptych": LayoutRecipe(
        key="triptych",
        label="Equal triptych",
        frames=(
            SlotFrame("a", 0.02, 0.06, 0.30, 0.88),
            SlotFrame("b", 0.35, 0.06, 0.30, 0.88),
            SlotFrame("c", 0.68, 0.06, 0.30, 0.88),
        ),
    ),
    "couple_center": LayoutRecipe(
        key="couple_center",
        label="Couple center with flanks",
        frames=(
            SlotFrame("left", 0.02, 0.08, 0.22, 0.84),
            SlotFrame("couple", 0.27, 0.05, 0.46, 0.90),
            SlotFrame("right", 0.76, 0.08, 0.22, 0.84),
        ),
    ),
    "grid_2x2": LayoutRecipe(
        key="grid_2x2",
        label="2×2 grid",
        frames=(
            SlotFrame("tl", 0.03, 0.05, 0.46, 0.43),
            SlotFrame("tr", 0.51, 0.05, 0.46, 0.43),
            SlotFrame("bl", 0.03, 0.52, 0.46, 0.43),
            SlotFrame("br", 0.51, 0.52, 0.46, 0.43),
        ),
    ),
    "grid_3x2": LayoutRecipe(
        key="grid_3x2",
        label="3×2 collage",
        frames=(
            SlotFrame("a", 0.02, 0.05, 0.31, 0.43),
            SlotFrame("b", 0.345, 0.05, 0.31, 0.43),
            SlotFrame("c", 0.67, 0.05, 0.31, 0.43),
            SlotFrame("d", 0.02, 0.52, 0.31, 0.43),
            SlotFrame("e", 0.345, 0.52, 0.31, 0.43),
            SlotFrame("f", 0.67, 0.52, 0.31, 0.43),
        ),
    ),
    "panorama_bar": LayoutRecipe(
        key="panorama_bar",
        label="Wide panorama + bar",
        frames=(
            SlotFrame("pano", 0.02, 0.05, 0.96, 0.58),
            SlotFrame("a", 0.02, 0.67, 0.31, 0.28),
            SlotFrame("b", 0.345, 0.67, 0.31, 0.28),
            SlotFrame("c", 0.67, 0.67, 0.31, 0.28),
        ),
    ),
    "asym_five": LayoutRecipe(
        key="asym_five",
        label="Asymmetric five",
        frames=(
            SlotFrame("hero", 0.02, 0.05, 0.58, 0.90),
            SlotFrame("a", 0.63, 0.05, 0.35, 0.28),
            SlotFrame("b", 0.63, 0.36, 0.35, 0.28),
            SlotFrame("c", 0.63, 0.67, 0.17, 0.28),
            SlotFrame("d", 0.81, 0.67, 0.17, 0.28),
        ),
    ),
    "transparent_inset": LayoutRecipe(
        key="transparent_inset",
        label="Transparent specialty inset",
        frames=(
            SlotFrame("inset", 0.18, 0.15, 0.64, 0.70),
        ),
    ),
    "flyleaf_center": LayoutRecipe(
        key="flyleaf_center",
        label="Flyleaf centered plate",
        frames=(
            SlotFrame("plate", 0.28, 0.20, 0.44, 0.60),
        ),
    ),
    "chapter_opener": LayoutRecipe(
        key="chapter_opener",
        label="Chapter opener hero",
        frames=(
            SlotFrame("opener", 0.08, 0.10, 0.84, 0.80),
        ),
    ),
    "eight_montage": LayoutRecipe(
        key="eight_montage",
        label="Eight-up montage",
        frames=(
            SlotFrame("a", 0.02, 0.04, 0.23, 0.44),
            SlotFrame("b", 0.265, 0.04, 0.23, 0.44),
            SlotFrame("c", 0.505, 0.04, 0.23, 0.44),
            SlotFrame("d", 0.75, 0.04, 0.23, 0.44),
            SlotFrame("e", 0.02, 0.52, 0.23, 0.44),
            SlotFrame("f", 0.265, 0.52, 0.23, 0.44),
            SlotFrame("g", 0.505, 0.52, 0.23, 0.44),
            SlotFrame("h", 0.75, 0.52, 0.23, 0.44),
        ),
    ),
}


STYLES: tuple[str, ...] = (
    "Traditional Gold",
    "Modern Minimal",
    "Candid Lifestyle",
    "Luxury Velvet",
    "Floral Soft",
    "Royal Mandap",
    "Crystal White",
    "Vintage Film",
    "Bold Contemporary",
    "Pastel Storybook",
)

# Map LIBRARY style labels → catalog style_family (Traditional | Candid).
STYLE_FAMILY_BY_STYLE: dict[str, str] = {
    "Traditional Gold": "traditional",
    "Royal Mandap": "traditional",
    "Floral Soft": "traditional",
    "Vintage Film": "traditional",
    "Crystal White": "traditional",
    "Modern Minimal": "candid",
    "Candid Lifestyle": "candid",
    "Luxury Velvet": "candid",
    "Bold Contemporary": "candid",
    "Pastel Storybook": "candid",
}


def style_family_for(style_label: str) -> str:
    if style_label in STYLE_FAMILY_BY_STYLE:
        return STYLE_FAMILY_BY_STYLE[style_label]
    lower = style_label.lower()
    if "traditional" in lower or "royal" in lower or "mandap" in lower:
        return "traditional"
    return "candid"


# Album sheet-count profiles used by TN / pan-India printers.
SHEET_PROFILES: tuple[dict, ...] = (
    {
        "key": "compact12",
        "label": "Compact 12-sheet",
        "sheet_count": 12,
        "sizes": ("12x36", "12x30"),
    },
    {
        "key": "standard16",
        "label": "Standard 16-sheet",
        "sheet_count": 16,
        "sizes": ("12x36", "12x24"),
    },
    {
        "key": "story20",
        "label": "Story 20-sheet",
        "sheet_count": 20,
        "sizes": ("12x36",),
    },
    {
        "key": "parent10",
        "label": "Parent mini 10-sheet",
        "sheet_count": 10,
        "sizes": ("12x18", "10x15"),
    },
    {
        "key": "premium24",
        "label": "Premium 24-sheet",
        "sheet_count": 24,
        "sizes": ("12x36",),
    },
)
