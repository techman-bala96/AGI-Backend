"""Write a print PDF from already-rendered pages.

Pages are stored as they are. A preview-sized page is not marked as 300 dpi.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image


def write_print_pdf(pages: list[Image.Image], path: Path) -> Path:
    if not pages:
        raise ValueError("A print PDF needs at least one page.")
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = [page.convert("RGB") for page in pages]
    rgb[0].save(path, "PDF", save_all=True, append_images=rgb[1:])
    return path
