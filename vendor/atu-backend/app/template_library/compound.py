"""Combined slots, measured from the five Drive 15×28 sheets.

Two rules, taken from those sheets and applied here:

* Union, one photograph. Two layers share a full edge with no paper gap and
  the fill is one connected region. Sheet 1_6's top band is this: Rectangle 4
  ends at x=4200 and Rectangle 4 copy starts at x=4200, same top and height.
  The library stores that as one slot split into a left part and a right part.
  The fold is the seam. Faces stay off the seam.

* Subtraction, one photograph in the remainder and a separate photograph in
  each window. A higher frame overlaps a lower frame. Sheet 1_10's right
  panel is overlapped by the three stacked frames (575 px of each frame).
  The panel's visible mask is its rectangle minus those intersections.
  Faces of the panel photograph stay in the remainder, not in a window.

A white gap of about 12–48 px means the slots are separate photographs even
when their layer bounds nearly touch. Sheet 1_9's right page is a third case:
each layer is its own capsule mask (rounded end, square body running off the
page) and the capsules are staggered, so the column reads as one stepped
group while each capsule keeps its own photograph.
"""
from __future__ import annotations


def fold_ratio_of(rect: tuple[int, int, int, int], page_w: int) -> float | None:
    x, _y, w, _h = rect
    if w < 2:
        return None
    mid = page_w / 2
    if x < mid < x + w:
        return (mid - x) / w
    return None


def cutouts_for(
    rects: tuple[tuple[int, int, int, int], ...] | list[tuple[int, int, int, int]],
    index: int,
) -> list[tuple[float, float, float, float]]:
    """Holes in this slot, in its own 0..1 coordinates.

    Only the larger frame is the photograph that is cut. The smaller frame
    keeps its own photograph.
    """
    x, y, w, h = rects[index]
    area = w * h
    if area < 1:
        return []
    holes: list[tuple[float, float, float, float]] = []
    for other_index, (ox, oy, ow, oh) in enumerate(rects):
        if other_index == index or ow * oh > area:
            continue
        ix1, iy1 = max(x, ox), max(y, oy)
        ix2, iy2 = min(x + w, ox + ow), min(y + h, oy + oh)
        iw, ih = ix2 - ix1, iy2 - iy1
        if iw < 8 or ih < 8:
            continue
        overlap = iw * ih
        if overlap < 0.04 * area and overlap < 0.12 * ow * oh:
            continue
        holes.append(((ix1 - x) / w, (iy1 - y) / h, iw / w, ih / h))
    return holes


def union_parts(
    rect: tuple[int, int, int, int], page_w: int
) -> list[dict] | None:
    """Left and right halves of a slot that crosses the fold. One photograph."""
    ratio = fold_ratio_of(rect, page_w)
    if ratio is None:
        return None
    x, y, w, h = rect
    fold = int(round(page_w / 2))
    return [
        {"name": "left", "x": x, "y": y, "w": fold - x, "h": h},
        {"name": "right", "x": fold, "y": y, "w": x + w - fold, "h": h},
    ]
