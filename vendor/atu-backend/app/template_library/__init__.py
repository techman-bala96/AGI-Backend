"""Programmatic Indian album template library (≥50 multi-sheet packs per event)."""

from app.template_library.generator import (
    EVENT_KEYS,
    generate_all_library,
    generate_event_library,
    library_template_id,
)

__all__ = [
    "EVENT_KEYS",
    "generate_all_library",
    "generate_event_library",
    "library_template_id",
]
