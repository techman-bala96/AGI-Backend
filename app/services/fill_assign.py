"""Global photo-to-slot assignment.

No photo is used twice. An exact people match wins. When none exists, the
best unused photo is still placed and the slot is flagged as a partial match.
Optional slots with nothing good stay empty so the layout can hide them.
"""
from __future__ import annotations

from dataclasses import dataclass, field


MAIN_ROLES = {"bride", "groom", "birthday_person", "mother", "baby"}


@dataclass
class PhotoIn:
    id: str
    people: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)
    unregistered_faces: int = 0
    face_boxes: list[tuple[float, float, float, float]] = field(default_factory=list)
    width: int = 1000
    height: int = 1000
    quality: float = 0.5
    culled: bool = False
    corrupt: bool = False
    shot_type: str = "portrait"
    look: str = "both"
    event_ok: bool = True
    low_res: bool = False
    ambiguous: set[str] = field(default_factory=set)
    face_too_small: bool = False
    eyes_closed: bool = False
    chapter: str = ""
    taken_at: str = ""
    # Layer-info fill: series from the photo (e.g. thaali, couple) and words from its name.
    series: str = ""
    words: set[str] = field(default_factory=set)
    # A near-duplicate upload offered only because there are fewer distinct photos
    # than holes. It costs more than any distinct photo and is flagged when used.
    spare: bool = False
    # Same picture as other uploads (near-duplicate group). One sheet never shows a
    # picture twice, so two photos of one group are kept on different sheets.
    group: str = ""
    # Compact normalized color histogram for per-sheet visual diversity.
    visual_sig: list[float] = field(default_factory=list)
    # Measured sharpness (edge variance) for subtle quality tie-breaking.
    sharpness: float = 0.0


# Extra cost of a spare (near-duplicate) frame: a distinct photo always wins when one fits.
SPARE_PENALTY = 25.0
SPARE_NOTE = (
    "Second frame of a similar photo: there are fewer distinct photos than holes, "
    "so another uploaded copy fills this hole. Swap it in the editor if you prefer."
)


def offer_spare_frames(slots: list["SlotIn"], photos: list[PhotoIn], rejected: set[str]) -> list[PhotoIn]:
    """When distinct photos run out, offer the set-aside near-duplicate uploads as spares.

    The golden shoot repeats 19 pictures across its 38 holes. Setting every
    near-duplicate aside left half the album empty. Rejected (unreadable,
    blurred, unsupported) files are never offered, and each upload is still
    used at most once.
    """
    from dataclasses import replace

    distinct = [p for p in photos if not p.culled and not p.corrupt]
    required = [s for s in slots if not s.optional]
    if len(distinct) >= len(required):
        return photos
    return [
        replace(p, culled=False, spare=True) if (p.culled and not p.corrupt and p.id not in rejected) else p
        for p in photos
    ]


@dataclass
class SlotIn:
    id: str
    required: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)
    roles: set[str] = field(default_factory=set)
    min_count: int = 0
    max_count: int = 99
    aspect: float = 1.0
    optional: bool = False
    look: str = "both"
    avoid_shot: str = ""
    shot_type: str = ""
    mask: dict | None = None
    order: int = 0
    chapter: str = ""
    content: str = "people"
    fold_u: float | None = None
    x_pct: float = 0
    y_pct: float = 0
    w_pct: float = 0
    h_pct: float = 0
    compound_group: str = ""
    compound_fill: str = ""
    compound_op: str = "add"
    # Set from the slot layer info (placing | rule | edit), see layer_info_fill.
    series: str = ""
    placing: str = ""
    placing_words: set[str] = field(default_factory=set)
    edit: str = ""
    # Framing from placing as a band of (largest face height / photo height), e.g. full body.
    framing: tuple[float, float] | None = None
    unchecked_roles: list[str] = field(default_factory=list)
    allow_uncovered: bool = False
    # The album sheet (spread) this slot is on.
    sheet: str = ""


@dataclass
class Placement:
    slot_id: str
    photo_id: str | None
    match: str
    missing: list[str]
    warning: str
    score: float


def crop_containing(
    width: int,
    height: int,
    box: tuple[float, float, float, float],
    aspect: float,
) -> tuple[float, float, float, float] | None:
    """Return a crop (x, y, w, h) in pixels of `aspect` that contains `box`.

    None when the protected region cannot fit without being cut.
    """
    if width <= 0 or height <= 0 or aspect <= 0:
        return None
    bx, by, bw, bh = box
    if bw <= 1 or bh <= 1:
        return None
    if bw / bh > aspect:
        cw, ch = bw, bw / aspect
    else:
        ch, cw = bh, bh * aspect
    cw *= 1.06
    ch *= 1.06
    if cw > width or ch > height:
        if bw / bh > aspect:
            cw, ch = bw, bw / aspect
        else:
            ch, cw = bh, bh * aspect
        if cw > width + 0.5 or ch > height + 0.5:
            return None
    cx, cy = bx + bw / 2, by + bh / 2
    x, y = cx - cw / 2, cy - ch / 2
    x = min(max(0.0, x), width - cw)
    y = min(max(0.0, y), height - ch)
    if x > bx + 0.5 or y > by + 0.5 or x + cw < bx + bw - 0.5 or y + ch < by + bh - 0.5:
        return None
    return (x, y, cw, ch)


def protected_box(width: int, height: int, faces: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float] | None:
    """Expand face boxes to hair, shoulders and torso. Faces are pixels (x, y, w, h)."""
    if not faces:
        return None
    x0, y0, x1, y1 = width, height, 0.0, 0.0
    for x, y, w, h in faces:
        x0 = min(x0, x - 0.35 * w)
        y0 = min(y0, y - 0.7 * h)
        x1 = max(x1, x + w + 0.35 * w)
        y1 = max(y1, y + h + 0.35 * h)
    x0 = max(0.0, x0)
    y0 = max(0.0, y0)
    x1 = min(float(width), x1)
    y1 = min(float(height), y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def crop_fits(photo: PhotoIn, aspect: float) -> bool:
    if photo.corrupt or photo.width < 2 or photo.height < 2:
        return False
    if not photo.face_boxes:
        return True
    box = protected_box(photo.width, photo.height, photo.face_boxes)
    if box is None:
        return False
    return crop_containing(photo.width, photo.height, box, aspect) is not None


def _name(slot: SlotIn, person_id: str) -> str:
    return slot.names.get(person_id, person_id.replace("_", " ").title())


def _count_conflict(slot: SlotIn) -> str:
    n = len(slot.required)
    if n and slot.max_count < n:
        return f"This hole allows at most {slot.max_count} faces but {n} people are required."
    if n and slot.min_count > n:
        return f"This hole asks for at least {slot.min_count} faces but only {n} people are required."
    return ""


def shape_of(aspect: float) -> str:
    if aspect >= 1.35:
        return "horizontal"
    if aspect <= 0.9:
        return "vertical"
    return "square"


def photo_kind(photo: PhotoIn) -> str:
    if photo.shot_type in ("portrait", "couple", "family", "group", "detail", "candid"):
        return photo.shot_type
    count = len(photo.face_boxes) or len(photo.people)
    if count >= 3:
        return "group"
    if count == 2:
        return "couple"
    if count == 1:
        return "portrait"
    return "detail"


def slot_kind(slot: SlotIn) -> str:
    if slot.shot_type in ("portrait", "couple", "family", "group", "detail", "candid"):
        return slot.shot_type
    if slot.max_count <= 1:
        return "portrait"
    if slot.max_count == 2:
        return "couple"
    return "group"



PANORAMIC_ASPECT = 3.5


def _primary_faces(
    faces: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Foreground subjects: faces at least 65% as tall as the largest face in the shot.
    Preserves all main subjects in couples and groups while ignoring tiny distant
    background faces or false-positive detections."""
    if len(faces) <= 1:
        return faces
    head = max(f[3] for f in faces)
    return [f for f in faces if f[3] >= 0.65 * head] or faces


def _panoramic_fit_crop(
    width: int,
    height: int,
    faces: list[tuple[float, float, float, float]],
    aspect: float,
    mask_points: list | None = None,
    parts: list | None = None,
) -> tuple[float, float, float, float] | None:
    """For ultra-thin panoramic / capsule slots (aspect >= PANORAMIC_ASPECT), find a
    cover crop where every face's hair crown, ears, and chin/upper-neck sit cleanly
    inside the slot's actual visible mask polygon. Returns None if any head or chin
    would be clipped."""
    from .slot_mask import head_chin_clearance

    if width <= 0 or height <= 0 or aspect <= 0:
        return None
    if width / height > aspect:
        full_w, full_h = height * aspect, float(height)
    else:
        full_w, full_h = float(width), width / aspect
    if not faces:
        return ((width - full_w) / 2, (height - full_h) / 2, full_w, full_h)
    faces = _primary_faces(faces)
    x0 = min(f[0] for f in faces)
    x1 = max(f[0] + f[2] for f in faces)
    crown_top = min(max(0.0, f[1] - 0.42 * f[3]) for f in faces)
    chin_bot = max(min(float(height), f[1] + f[3] + 0.12 * f[3]) for f in faces)
    y0 = min(f[1] for f in faces)
    y1 = max(f[1] + f[3] for f in faces)
    head = max(f[3] for f in faces)
    poly = mask_points if mask_points and len(mask_points) >= 3 else [[0, 0], [1, 0], [1, 1], [0, 1]]
    wide_multi = len(faces) >= 2 and (x1 - x0) / max(1.0, float(width)) > 0.40
    scales = (1.0,) if wide_multi else (1.0, 0.94, 0.88)
    for scale in scales:
        cw, ch = full_w * scale, full_h * scale
        if chin_bot - crown_top > ch * 0.985:
            continue
        cx = (x0 + x1) / 2
        mid = min(max(0.0, cx - cw / 2), width - cw)
        xs = sorted({round(mid, 3)} | {round((width - cw) * i / 8, 3) for i in range(9)}, key=lambda v: abs(v - mid))
        cys = [
            (crown_top + chin_bot) / 2,
            (y0 + y1) / 2,
            y0 - 0.45 * head + ch / 2,
        ]
        for cy in cys:
            y = min(max(0.0, cy - ch / 2), height - ch)
            for x in xs:
                ok, _sev = head_chin_clearance(faces, width, height, (x, y, cw, ch), poly, parts=parts)
                if ok:
                    return (x, y, cw, ch)
    return None


def cover_crop(
    width: int,
    height: int,
    faces: list[tuple[float, float, float, float]],
    aspect: float,
    mask_points: list | None = None,
    parts: list | None = None,
) -> tuple[float, float, float, float] | None:
    """A loose crop like the golden output: the largest crop with the slot aspect (cover),
    placed so every face sits inside with headroom, shrunk only when a head would fall
    outside the slot's visible shape. None when no such crop keeps the people in view."""
    from .slot_mask import people_inside_mask

    if width <= 0 or height <= 0 or aspect <= 0:
        return None
    if width / height > aspect:
        full_w, full_h = height * aspect, float(height)
    else:
        full_w, full_h = float(width), width / aspect
    if not faces:
        return ((width - full_w) / 2, (height - full_h) / 2, full_w, full_h)
    x0 = min(f[0] for f in faces)
    y0 = min(f[1] for f in faces)
    x1 = max(f[0] + f[2] for f in faces)
    y1 = max(f[1] + f[3] for f in faces)
    head = max(f[3] for f in faces)
    polygon = mask_points if mask_points and len(mask_points) >= 3 else None
    wide_multi = len(faces) >= 2 and (x1 - x0) / max(1.0, float(width)) > 0.40
    scales = (1.0,) if wide_multi else (1.0, 0.94, 0.88, 0.8, 0.72)
    for scale in scales:
        cw, ch = full_w * scale, full_h * scale
        cx = (x0 + x1) / 2
        mid = min(max(0.0, cx - cw / 2), width - cw)
        # Centred on the people first, then slid sideways so a head can move out from
        # under a photo or frame drawn above this slot (the golden layouts do this).
        xs = sorted({round(mid, 3)} | {round((width - cw) * i / 8, 3) for i in range(9)}, key=lambda v: abs(v - mid))
        for cy in (y0 - 0.6 * head - 0.12 * ch + ch / 2, (y0 + y1) / 2):
            y = min(max(0.0, cy - ch / 2), height - ch)
            for x in xs:
                if x > x0 + 0.5 or y > max(0.0, y0 - 0.25 * head) + 0.5 or x + cw < x1 - 0.5 or y + ch < y1 - 0.5:
                    continue
                if (polygon or parts) and people_inside_mask(faces, width, height, (x, y, cw, ch), polygon or [[0, 0], [1, 0], [1, 1], [0, 1]], parts=parts) is not None:
                    continue
                return (x, y, cw, ch)
    if aspect >= PANORAMIC_ASPECT:
        return _panoramic_fit_crop(width, height, faces, aspect, mask_points, parts)
    return None

def least_bad_crop(
    width: int,
    height: int,
    faces: list[tuple[float, float, float, float]],
    aspect: float,
) -> tuple[float, float, float, float]:
    """Always a crop: the largest crop with the slot aspect (cover, never stretched).

    Used when no crop keeps every person whole. Heads win over bodies: the crop is
    centred on the faces across and keeps the top of the highest head with a little
    headroom, so a wide strip cuts at the chest, never through a face.
    """
    width, height = max(1, int(width)), max(1, int(height))
    aspect = aspect if aspect > 0 else width / height
    if width / height > aspect:
        cw, ch = height * aspect, float(height)
    else:
        cw, ch = float(width), width / aspect
    if not faces:
        return ((width - cw) / 2, (height - ch) / 2, cw, ch)
    if aspect >= PANORAMIC_ASPECT:
        faces = _primary_faces(faces)
    x0 = min(f[0] for f in faces)
    y0 = min(f[1] for f in faces)
    x1 = max(f[0] + f[2] for f in faces)
    y1 = max(f[1] + f[3] for f in faces)
    head = max(f[3] for f in faces)
    x = min(max(0.0, (x0 + x1) / 2 - cw / 2), width - cw)
    crown_top = min(max(0.0, f[1] - 0.42 * f[3]) for f in faces)
    chin_bot = max(min(float(height), f[1] + f[3] + 0.12 * f[3]) for f in faces)
    top = y0 - 0.45 * head
    # Keep crowns and chins balanced when the strip is tall enough for all of them.
    if chin_bot - crown_top <= ch:
        y = (crown_top + chin_bot) / 2 - ch / 2
    elif y1 - top <= ch:
        y = top - max(0.0, (ch - (y1 - top)) * 0.25)
    else:
        y = top
    y = min(max(0.0, y), height - ch)
    return (x, y, cw, ch)


def fill_crop(
    width: int,
    height: int,
    faces: list[tuple[float, float, float, float]],
    aspect: float,
    mask: dict | None = None,
) -> tuple[float, float, float, float]:
    """The crop the fill stores for a photo in a slot, in photo pixels (x, y, w, h).

    Loose cover first (golden look), then the widest mask-safe crop, then the tight
    crop around the people, and last the least-bad cover crop. Always returns a crop.
    """
    mask = mask if isinstance(mask, dict) else {}
    points = mask.get("points") if isinstance(mask.get("points"), list) else None
    parts = mask.get("parts") if isinstance(mask.get("parts"), list) else None
    w, h = max(1, int(width)), max(1, int(height))
    crop = cover_crop(w, h, faces, aspect, points, parts)
    if crop is None and (points or parts) and faces:
        x0 = min(f[0] for f in faces)
        x1 = max(f[0] + f[2] for f in faces)
        wide_multi = len(faces) >= 2 and (x1 - x0) / max(1.0, float(w)) > 0.40
        if not wide_multi:
            cand = mask_safe_crop(w, h, faces, aspect, points or [[0, 0], [1, 0], [1, 1], [0, 1]], parts)
            if cand is not None and crop_zoom(w, h, cand, aspect) >= 0.72:
                crop = cand
    if crop is None:
        crop = least_bad_crop(w, h, faces, aspect)
    return crop


def crop_zoom(width: int, height: int, crop: tuple[float, float, float, float], aspect: float) -> float:
    """How much of the full cover crop the stored crop keeps across (1.0 = full cover)."""
    w, h = max(1, int(width)), max(1, int(height))
    full_w = h * aspect if w / h > aspect else float(w)
    return max(0.0, min(1.0, crop[2] / max(1.0, full_w)))


def spread_repeats(
    slots: list[SlotIn],
    photos: list[PhotoIn],
    cost: list[list[float]],
    chosen: dict[int, int],
    empty_col: int,
) -> dict[int, int]:
    """No picture twice on one sheet.

    Near-duplicate uploads of one picture (spare frames) may fill holes on other
    sheets. When the assignment puts two of them on the same sheet, the cheaper
    exchange with another sheet (or an unused photo) moves one away.
    """
    blocked = 4000.0
    chosen = dict(chosen)

    def group(pi: int) -> str:
        p = photos[pi]
        return p.group or p.id

    def sheet_groups(sheet: str, skip: int) -> set[str]:
        return {
            group(pi)
            for si, pi in chosen.items()
            if si != skip and pi != empty_col and pi < len(photos) and slots[si].sheet == sheet
        }

    for _ in range(4 * max(1, len(slots))):
        conflicts: list[tuple[int, int]] = []
        seen: dict[tuple[str, str], int] = {}
        for si in sorted(chosen):
            pi = chosen[si]
            if pi == empty_col or pi >= len(photos) or not slots[si].sheet:
                continue
            key = (slots[si].sheet, group(pi))
            if key in seen:
                conflicts.append((seen[key], si))
            else:
                seen[key] = si
        if not conflicts:
            break
        moved = False
        used = {p for p in chosen.values()}
        for first_si, second_si in conflicts:
            # Try moving either slot of the conflicting pair; pick the lowest-cost valid swap.
            candidates = sorted(
                (first_si, second_si),
                key=lambda s_idx: cost[s_idx][chosen[s_idx]],
                reverse=True,
            )
            best: tuple[float, int, int, int | None] | None = None
            for si in candidates:
                pi = chosen[si]
                here = slots[si].sheet
                for qi in range(len(photos)):
                    if qi in used or cost[si][qi] >= blocked or group(qi) in sheet_groups(here, si):
                        continue
                    delta = cost[si][qi] - cost[si][pi]
                    if best is None or delta < best[0]:
                        best = (delta, si, qi, None)
                for sk, pk in chosen.items():
                    if sk == si or pk == empty_col or pk >= len(photos) or slots[sk].sheet == here:
                        continue
                    if cost[si][pk] >= blocked or cost[sk][pi] >= blocked:
                        continue
                    if group(pk) in sheet_groups(here, si) or group(pi) in sheet_groups(slots[sk].sheet, sk):
                        continue
                    delta = cost[si][pk] + cost[sk][pi] - cost[si][pi] - cost[sk][pk]
                    if best is None or delta < best[0]:
                        best = (delta, si, pk, sk)
            if best is not None:
                _delta, si, qi, sk = best
                pi = chosen[si]
                if sk is not None:
                    chosen[sk] = pi
                chosen[si] = qi
                moved = True
                break
            # Fallback: 3-way rotation across three sheets (si <- sm <- sk <- si) when
            # every 2-way swap is blocked by an existing group on the partner sheet.
            best3: tuple[float, int, int, int] | None = None
            for si in candidates:
                pi = chosen[si]
                here = slots[si].sheet
                g_here = sheet_groups(here, si)
                g_pi = group(pi)
                for sk, pk in chosen.items():
                    if sk == si or pk == empty_col or pk >= len(photos):
                        continue
                    sh_k = slots[sk].sheet
                    if not sh_k or sh_k == here or cost[sk][pi] >= blocked:
                        continue
                    if g_pi in sheet_groups(sh_k, sk):
                        continue
                    g_pk = group(pk)
                    for sm, pm in chosen.items():
                        if sm in (si, sk) or pm == empty_col or pm >= len(photos):
                            continue
                        sh_m = slots[sm].sheet
                        if not sh_m or sh_m in (here, sh_k):
                            continue
                        if cost[sm][pk] >= blocked or cost[si][pm] >= blocked:
                            continue
                        if group(pm) in g_here or g_pk in sheet_groups(sh_m, sm):
                            continue
                        delta = (
                            cost[si][pm] + cost[sk][pi] + cost[sm][pk]
                            - cost[si][pi] - cost[sk][pk] - cost[sm][pm]
                        )
                        if best3 is None or delta < best3[0]:
                            best3 = (delta, si, sk, sm)
            if best3 is not None:
                _delta, si, sk, sm = best3
                pi, pk, pm = chosen[si], chosen[sk], chosen[sm]
                chosen[sk] = pi
                chosen[sm] = pk
                chosen[si] = pm
                moved = True
                break
        if not moved:
            break

    # Second pass: per-sheet visual diversity. If two distinct photos on the same sheet
    # have nearly identical color histograms (cos >= 0.96), swap one with an unused or
    # other-sheet photo when assignment cost stays nearly identical (delta <= 15).
    def _vsim(a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        return sum(x * y for x, y in zip(a, b))

    def _max_sheet_sim(sheet: str, cand_pi: int, skip_si: int) -> float:
        sig = photos[cand_pi].visual_sig
        if not sig:
            return 0.0
        best_s = 0.0
        for osi, opi in chosen.items():
            if osi == skip_si or opi == empty_col or opi >= len(photos) or slots[osi].sheet != sheet:
                continue
            best_s = max(best_s, _vsim(sig, photos[opi].visual_sig))
        return best_s

    for _ in range(2 * max(1, len(slots))):
        improved = False
        by_sheet: dict[str, list[int]] = {}
        for si, pi in chosen.items():
            if pi != empty_col and pi < len(photos) and slots[si].sheet:
                by_sheet.setdefault(slots[si].sheet, []).append(si)
        for sheet, sis in by_sheet.items():
            for idx_a in range(len(sis)):
                for idx_b in range(idx_a + 1, len(sis)):
                    sa, sb = sis[idx_a], sis[idx_b]
                    pa_i, pb_i = chosen[sa], chosen[sb]
                    sim_now = _vsim(photos[pa_i].visual_sig, photos[pb_i].visual_sig)
                    if sim_now < 0.96:
                        continue
                    # Try swapping sb with another sheet slot or unused photo of near-equal cost.
                    used_set = set(chosen.values())
                    best_swap: tuple[float, int, int | None] | None = None
                    for qi in range(len(photos)):
                        if qi in used_set or cost[sb][qi] >= blocked or group(qi) in sheet_groups(sheet, sb):
                            continue
                        delta = cost[sb][qi] - cost[sb][pb_i]
                        if delta <= 15.0 and _max_sheet_sim(sheet, qi, sb) < sim_now - 0.03:
                            if best_swap is None or delta < best_swap[0]:
                                best_swap = (delta, qi, None)
                    for sk, pk in chosen.items():
                        if sk == sb or pk == empty_col or pk >= len(photos) or slots[sk].sheet == sheet:
                            continue
                        if cost[sb][pk] >= blocked or cost[sk][pb_i] >= blocked:
                            continue
                        if group(pk) in sheet_groups(sheet, sb) or group(pb_i) in sheet_groups(slots[sk].sheet, sk):
                            continue
                        delta = cost[sb][pk] + cost[sk][pb_i] - cost[sb][pb_i] - cost[sk][pk]
                        if delta <= 15.0 and _max_sheet_sim(sheet, pk, sb) < sim_now - 0.03 and _max_sheet_sim(slots[sk].sheet, pb_i, sk) < 0.96:
                            if best_swap is None or delta < best_swap[0]:
                                best_swap = (delta, pk, sk)
                    if best_swap is not None:
                        _d, qi, sk = best_swap
                        if sk is not None:
                            chosen[sk] = pb_i
                        chosen[sb] = qi
                        improved = True
                        break
                if improved:
                    break
            if improved:
                break
        if not improved:
            break
    return chosen


def mask_safe_crop(width: int, height: int, faces: list[tuple[float, float, float, float]], aspect: float, mask_points: list, parts: list | None = None):
    """The widest crop (up to full cover) that keeps every head and hand inside the mask, or None."""
    from .slot_mask import people_inside_mask

    if not faces:
        return (0.0, 0.0, float(width), float(height))
    box = protected_box(width, height, faces)
    base = crop_containing(width, height, box, aspect) if box else None
    if base is None:
        return None
    x, y, w, h = base
    cx, cy = x + w / 2, y + h / 2
    max_w = float(width)
    max_h = max_w / aspect
    if max_h > height:
        max_h = float(height)
        max_w = max_h * aspect
    scales = []
    step = w
    while step <= max_w + 1:
        scales.append(step / w)
        step *= 1.07
    if not scales or abs(scales[-1] * w - max_w) > 1:
        scales.append(max_w / w)
    # Loosest first, like the golden output: the widest crop that still keeps every
    # head and hand inside the mask, not the tightest one around the faces.
    # At each size, slide the crop (nearest to the people first) so heads move out
    # from under a frame or another photo drawn above this slot.
    for scale in sorted(scales, reverse=True):
        nw, nh = min(w * scale, float(width)), min(h * scale, float(height))
        mid_x = min(max(0.0, cx - nw / 2), width - nw)
        mid_y = min(max(0.0, cy - nh / 2), height - nh)
        xs = sorted({round(mid_x, 3)} | {round((width - nw) * i / 8, 3) for i in range(9)}, key=lambda v: abs(v - mid_x))
        ys = sorted({round(mid_y, 3)} | {round((height - nh) * i / 4, 3) for i in range(5)}, key=lambda v: abs(v - mid_y))
        tries = sorted(((nx, ny) for nx in xs for ny in ys), key=lambda t: abs(t[0] - mid_x) + abs(t[1] - mid_y))
        for nx, ny in tries:
            if people_inside_mask(faces, width, height, (nx, ny, nw, nh), mask_points, parts=parts) is None:
                return (nx, ny, nw, nh)
    return None


def image_gate(slot: SlotIn, photo: PhotoIn) -> str | None:
    """Stage 3. None means the photo may be considered for this slot."""
    if photo.culled or photo.corrupt:
        return "unusable file"
    kind = slot_kind(slot)
    pkind = photo_kind(photo)
    # Never slice one face out of a couple or group to fill a portrait hole.
    if kind == "portrait" and pkind != "portrait":
        return "portrait slot needs a real portrait photo"
    if kind == "detail" and pkind in ("couple", "group", "family"):
        return "detail slot cannot take a people photo"
    if kind == "couple" and max(len(photo.face_boxes), len(photo.people) + photo.unregistered_faces) >= 5:
        return "group photo does not suit a couple slot"
    slot_shape = shape_of(slot.aspect)
    ratio = photo.width / max(1, photo.height)
    photo_shape = "horizontal" if ratio >= 1.15 else "vertical" if ratio <= 0.9 else "square"
    if slot_shape == "horizontal" and photo_shape == "vertical":
        return "vertical photo does not suit a horizontal slot"
    if slot_shape == "vertical" and photo_shape == "horizontal":
        return "horizontal photo does not suit a vertical slot"
    if slot_shape == "horizontal" and photo_shape == "square" and kind == "portrait":
        return "a square portrait is not a horizontal composition"
    for x, y, w, h in photo.face_boxes:
        if y <= 1 or x <= 1 or (y + h) >= photo.height - 1 or (x + w) >= photo.width - 1:
            return "a face is already cut by the photo edge"
    mask = slot.mask or {}
    points = mask.get("points") if isinstance(mask, dict) else None
    parts = mask.get("parts") if isinstance(mask, dict) and isinstance(mask.get("parts"), list) else None
    ring = points or [[0, 0], [1, 0], [1, 1], [0, 1]]
    if slot.aspect >= PANORAMIC_ASPECT and photo.face_boxes:
        if _panoramic_fit_crop(photo.width, photo.height, photo.face_boxes, slot.aspect, ring, parts) is None:
            return "the slot crop would cut a head"
    else:
        if not crop_fits(photo, slot.aspect):
            return "the slot crop would cut a head"
    if points or parts:
        from .slot_mask import composition_suits, face_on_seam, shared_seams

        suit = composition_suits(str(mask.get("kind") or ""), len(photo.face_boxes) or len(photo.people), ratio)
        if suit:
            return suit
        if photo.face_boxes:
            if slot.aspect >= PANORAMIC_ASPECT:
                crop = _panoramic_fit_crop(photo.width, photo.height, photo.face_boxes, slot.aspect, ring, parts)
            else:
                crop = mask_safe_crop(photo.width, photo.height, photo.face_boxes, slot.aspect, ring, parts)
            if crop is None:
                return "a head or hand falls outside the visible mask"
            if parts and face_on_seam(photo.face_boxes, crop, shared_seams(parts)):
                return "a face sits on the seam between joined slots"
    if slot.content in ("building", "decor", "detail") and (photo.face_boxes or photo.people):
        return "this slot is for the place or an object, not a person"
    if slot.fold_u is not None and photo.face_boxes:
        from .slot_mask import face_on_fold

        crop = mask_safe_crop(photo.width, photo.height, photo.face_boxes, slot.aspect, points or [[0, 0], [1, 0], [1, 1], [0, 1]])
        if crop and face_on_fold(photo.face_boxes, crop, slot.fold_u):
            return "a face sits on the fold"
    if photo.eyes_closed:
        return "eyes closed or a face is not sharp"
    return None


LEAST_BAD_PENALTY = 150.0
LEAST_BAD_REASONS = {
    "a face is already cut by the photo edge",
    "the slot crop would cut a head",
    "a head or hand falls outside the visible mask",
    "a face sits on the seam between joined slots",
    "a face sits on the fold",
}


def _score(slot: SlotIn, photo: PhotoIn, gate: bool = True) -> tuple[float, str, list[str]] | None:
    """Return score, match kind, missing names. None when the photo cannot be used here.

    gate=False skips the image gate (used only for a least-bad fill of a layer-info slot).
    """
    rejected = image_gate(slot, photo) if gate else ("unusable file" if photo.culled or photo.corrupt else None)
    if rejected:
        return None
    required = set(slot.required)
    present = set(photo.people)
    # A slot whose rule asks for people never takes a photo with nobody in it.
    if slot.min_count >= 1 and slot.shot_type != "detail" and not present and not photo.face_boxes and not photo.unregistered_faces:
        return None
    missing_ids = sorted(required - present)
    covered = required & present
    # A photo that contains none of this hole's required people is the wrong role.
    # Leave the hole empty rather than drop the groom into his mother's frame.
    if required and not covered and not slot.allow_uncovered:
        return None
    extras = present - required
    if photo.face_boxes:
        prim_boxes = _primary_faces(photo.face_boxes)
        if len(prim_boxes) < len(photo.face_boxes):
            # Ignore tiny distant background faces when counting foreground subjects.
            count = max(len(present), len(prim_boxes))
        else:
            count = max(len(present) + photo.unregistered_faces, len(photo.face_boxes))
    else:
        count = len(present) + photo.unregistered_faces
    count_ok = slot.min_count <= count <= max(slot.max_count, len(required) or slot.max_count)
    # A group hole (room for more people than it names) may show other registered
    # people too, e.g. the bride in a family group, as long as the head count fits.
    group_extras_ok = bool(extras) and slot.max_count > len(required) and count_ok
    kind = "partial"
    if not required:
        # Every head counts: named people plus faces the recognizer could not name.
        kind = "exact" if slot.min_count <= (count or 1) <= slot.max_count else "partial"
    elif not missing_ids and (not extras or group_extras_ok):
        kind = "exact"
    # Ambiguous twin: do not call it exact.
    if covered & photo.ambiguous:
        kind = "partial"
    if required and not missing_ids and not count_ok and len(required) <= slot.max_count:
        kind = "partial"
    score = 0.0
    if kind == "exact" and required:
        score += 1000
    elif covered:
        score += 200 * (len(covered) / max(1, len(required)))
    elif not required:
        score += 120
    for pid in covered:
        score += 80 if _is_main(slot, pid) else 25
    if count_ok:
        score += 40
    else:
        if count > slot.max_count:
            excess = count - slot.max_count
            # Keep large group photos (4+ faces) out of 2-person couple slots.
            per_face = 260.0 if (slot.max_count <= 2 and count >= 4) else 150.0
            score -= per_face * excess
        elif count < slot.min_count:
            score -= 40.0 * (slot.min_count - count)
    score += max(0.0, photo.quality) * 30
    if slot.look and photo.look and slot.look != "both" and photo.look not in (slot.look, "both"):
        score -= 20
    else:
        score += 10
    if slot.avoid_shot and photo.shot_type == slot.avoid_shot:
        score -= 30
    if slot.chapter and photo.chapter:
        score += 220 if slot.chapter == photo.chapter else -90
    # Profile / candid spouse credit: in walking or fire-ritual couple shots, one spouse
    # often faces sideways or downward so face recognition confirms 1 of 2 main roles while
    # the other face remains an unrecognized face (no wrong registered role present).
    specific_series = {"thaali", "saptapadi", "kanya", "ritual", "mandap", "venue"}
    framing_in_band = False
    framing_dist = 0.0
    if slot.framing and photo.face_boxes:
        frac = max(h for _x, _y, _w, h in photo.face_boxes) / max(1, photo.height)
        lo, hi = slot.framing
        if lo <= frac <= hi:
            framing_in_band = True
        else:
            framing_dist = (lo - frac) if frac < lo else (frac - hi)

    if (
        len(required) == 2
        and len(covered) == 1
        and not extras
        and photo.unregistered_faces >= 1
        and (count_ok or (slot.series in specific_series and count <= slot.max_count + 1))
    ):
        series_hit = bool(slot.series and photo.series and slot.series == photo.series and slot.series in specific_series)
        word_hit = bool(slot.placing_words and photo.words and (slot.placing_words & photo.words))
        if series_hit or (framing_in_band and word_hit):
            score += 550 if count_ok else 420

    # Non-bride support role protection (e.g. groom+priest fire ritual should not be
    # taken by a bride+groom couple photo when a non-bride ritual photo exists).
    if "priest" in slot.roles and "bride" not in slot.roles:
        for pid in present:
            if "bride" in _name(slot, pid).lower():
                score -= 140
                break

    # Layer info placing: specific sub-scenes (thaali, saptapadi, ritual, mandap, venue)
    # carry stronger affinity and mismatch penalty so generic couple shots do not steal them.
    if slot.series and photo.series:
        if slot.series == photo.series:
            score += 320 if slot.series in specific_series else 220
        else:
            is_spec = slot.series in specific_series or photo.series in specific_series
            score -= 240 if is_spec else 90
    if slot.placing_words and photo.words:
        score += 35 * len(slot.placing_words & photo.words)
    if slot.framing and photo.face_boxes:
        if framing_in_band:
            score += 140
        else:
            score -= min(200.0, framing_dist * 900.0)
    if photo.sharpness > 0:
        score += min(8.0, photo.sharpness / 400.0)
    if photo.face_boxes and photo.width > 1 and photo.height > 1:
        # Framing like the golden output: a loose crop that shows the whole photo
        # wins over a tight zoom on one face (which cuts hair and looks pixelated).
        # Also penalise slots whose crop clips any detected face (e.g. a multi-height
        # group squeezed into a thin horizontal strip).
        fc = fill_crop(photo.width, photo.height, photo.face_boxes, slot.aspect, slot.mask)
        zoom = crop_zoom(photo.width, photo.height, fc, slot.aspect)
        fx, fy, fw, fh = fc
        head = max(f[3] for f in photo.face_boxes)
        primary = [f for f in photo.face_boxes if f[3] >= 0.65 * head] or photo.face_boxes
        x0 = min(f[0] for f in primary)
        y0 = min(f[1] for f in primary)
        x1 = max(f[0] + f[2] for f in primary)
        y1 = max(f[1] + f[3] for f in primary)
        if slot.aspect >= PANORAMIC_ASPECT:
            from .slot_mask import head_chin_clearance

            smask = slot.mask if isinstance(slot.mask, dict) else {}
            spoints = smask.get("points") if isinstance(smask.get("points"), list) else None
            sparts = smask.get("parts") if isinstance(smask.get("parts"), list) else None
            pano_faces = _primary_faces(photo.face_boxes)
            ok, sev = head_chin_clearance(pano_faces, photo.width, photo.height, fc, spoints, parts=sparts)
            if not ok:
                score -= 480.0 + 300.0 * min(1.0, sev)
            else:
                score += 60 * zoom - (90 if zoom < 0.5 else 0)
        else:
            faces_clipped = (
                fx > x0 + 1.0
                or fx + fw < x1 - 1.0
                or fy > max(0.0, y0 - 0.15 * head) + 1.0
                or fy + fh < min(float(photo.height), y1 + 0.15 * head) - 1.0
            )
            if faces_clipped:
                score -= 90
            else:
                score += 60 * zoom - (90 if zoom < 0.5 else 0)
    if photo.unregistered_faces and photo.unregistered_faces >= max(1, len(present)):
        score -= 35
    if not photo.event_ok:
        score -= 40
    if photo.low_res:
        score -= 10
    if photo.face_too_small:
        score -= 25
    if covered & photo.ambiguous:
        score -= 50
    # Optional holes refuse a weak fill.
    if slot.optional and score < 80:
        return None
    missing = [_name(slot, pid) for pid in missing_ids]
    return score, kind, missing


def _is_main(slot: SlotIn, person_id: str) -> bool:
    blob = f"{person_id} {slot.names.get(person_id, '')}".lower()
    if any(token in blob for token in ("father", "mother", "parent", "sister", "brother")):
        return False
    return any(token in blob for token in ("bride", "groom", "birthday"))


def hungarian_min(cost: list[list[float]]) -> list[tuple[int, int]]:
    """Minimum-cost assignment. Rectangular matrices are padded."""
    if not cost or not cost[0]:
        return []
    n, m = len(cost), len(cost[0])
    size = max(n, m)
    # Padding cells cost 0 (a uniform pad does not change the optimum). A large pad
    # value overflowed the "inf" sentinel once potentials went negative, so the last
    # padded row could undo an earlier optimal match.
    inf = float("inf")
    a = [[0.0] * size for _ in range(size)]
    for i in range(n):
        for j in range(m):
            a[i][j] = cost[i][j]
    u = [0.0] * (size + 1)
    v = [0.0] * (size + 1)
    p = [0] * (size + 1)
    way = [0] * (size + 1)
    for i in range(1, size + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (size + 1)
        used = [False] * (size + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            for j in range(1, size + 1):
                if used[j]:
                    continue
                cur = a[i0 - 1][j - 1] - u[i0] - v[j]
                if cur < minv[j]:
                    minv[j] = cur
                    way[j] = j0
                if minv[j] < delta:
                    delta = minv[j]
                    j1 = j
            for j in range(size + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    pairs = []
    for j in range(1, size + 1):
        if p[j] and p[j] <= n and j <= m:
            pairs.append((p[j] - 1, j - 1))
    return pairs


def _norm_rect(slot: SlotIn, x0: float, y0: float, bw: float, bh: float) -> list[list[float]]:
    return [
        [(slot.x_pct - x0) / bw, (slot.y_pct - y0) / bh],
        [(slot.x_pct + slot.w_pct - x0) / bw, (slot.y_pct - y0) / bh],
        [(slot.x_pct + slot.w_pct - x0) / bw, (slot.y_pct + slot.h_pct - y0) / bh],
        [(slot.x_pct - x0) / bw, (slot.y_pct + slot.h_pct - y0) / bh],
    ]


def fuse_compound_groups(slots: list[SlotIn]) -> tuple[list[SlotIn], dict[str, list[str]]]:
    """One photo for a joined group. Subtract parts cut the visible mask. Other groups stay separate."""
    from .slot_mask import fold_u as page_fold

    grouped: dict[str, list[SlotIn]] = {}
    rest: list[SlotIn] = []
    for slot in slots:
        if slot.compound_group and slot.compound_fill == "one_photo":
            grouped.setdefault(slot.compound_group, []).append(slot)
        else:
            rest.append(slot)
    members: dict[str, list[str]] = {}
    for items in grouped.values():
        adds = [s for s in items if s.compound_op != "subtract"] or items
        host = min(adds, key=lambda s: s.order)
        saved = [(s.x_pct, s.y_pct, s.w_pct, s.h_pct, s.compound_op) for s in items]
        add_boxes = [box for box in saved if box[4] != "subtract"] or saved
        x0 = min(box[0] for box in add_boxes)
        y0 = min(box[1] for box in add_boxes)
        x1 = max(box[0] + box[2] for box in add_boxes)
        y1 = max(box[1] + box[3] for box in add_boxes)
        bw, bh = max(x1 - x0, 0.1), max(y1 - y0, 0.1)
        host.x_pct, host.y_pct, host.w_pct, host.h_pct = x0, y0, bw, bh
        host.aspect = (bw / bh) * (28 / 15)
        host.fold_u = page_fold(x0, bw)
        host.mask = {
            "kind": "compound",
            "points": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]],
            "parts": [
                {
                    "op": "subtract" if op == "subtract" else "add",
                    "points": [
                        [(x - x0) / bw, (y - y0) / bh],
                        [(x + w - x0) / bw, (y - y0) / bh],
                        [(x + w - x0) / bw, (y + h - y0) / bh],
                        [(x - x0) / bw, (y + h - y0) / bh],
                    ],
                }
                for x, y, w, h, op in saved
            ],
        }
        for other in adds:
            host.required |= set(other.required)
            host.names.update(other.names)
        members[host.id] = [s.id for s in items if s.id != host.id]
        rest.append(host)
    return rest, members


def assign(slots: list[SlotIn], photos: list[PhotoIn]) -> list[Placement]:
    """One global assignment. Photos are never reused."""
    from .story_order import chapter_index

    slots = sorted(slots, key=lambda s: (chapter_index(s.chapter), s.order))
    usable = [p for p in photos if not p.culled and not p.corrupt]
    # Column per photo plus one "leave empty" column.
    width = len(usable) + 1
    empty_col = len(usable)
    cost: list[list[float]] = []
    detail: list[list[tuple[float, str, list[str]] | None]] = []
    least_bad: dict[tuple[int, int], str] = {}
    for slot_i, slot in enumerate(slots):
        row_cost = []
        row_detail = []
        for photo in usable:
            scored = _score(slot, photo)
            if scored is None and slot.allow_uncovered and not slot.optional:
                # No empty slots: when only the crop would cut a head (or fall outside the
                # mask), the photo may still be the least-bad fill. Shape and shot rules stay hard.
                reason = image_gate(slot, photo) or ""
                # A place/decor slot may take a photo with people in it when nothing tells the
                # app what the photo shows (no registered place or object, no analysis label).
                unknown_place = reason == "detail slot cannot take a people photo" and not photo.series
                soft = _score(slot, photo, gate=False) if (reason in LEAST_BAD_REASONS or unknown_place) else None
                if soft is not None:
                    least_bad[(slot_i, len(row_detail))] = reason
                    scored = (soft[0] - LEAST_BAD_PENALTY, "partial", soft[2])
            row_detail.append(scored)
            if scored is None:
                row_cost.append(4000.0)
            else:
                row_cost.append(-scored[0] + (SPARE_PENALTY if photo.spare else 0.0))
        # Leaving a required hole empty is worse than a weak positive score.
        # Leaving an optional hole empty beats a weak fill.
        # A layer-info slot takes any usable photo before it stays empty (no empty slots).
        row_cost.append(-5.0 if slot.optional else (2000.0 if slot.allow_uncovered else 50.0))
        row_detail.append(None)
        cost.append(row_cost)
        detail.append(row_detail)
    chosen = {slot_i: photo_i for slot_i, photo_i in hungarian_min(cost)} if cost else {}
    chosen = spread_repeats(slots, usable, cost, chosen, empty_col)
    used: set[int] = set()
    placements: list[Placement] = []
    for i, slot in enumerate(slots):
        photo_i = chosen.get(i, empty_col)
        if photo_i == empty_col or photo_i in used or photo_i >= len(usable):
            warning = _count_conflict(slot)
            if not usable:
                warning = (warning + " " if warning else "") + "No usable photo is left."
            elif slot.optional:
                warning = (warning + " " if warning else "") + "Nothing good enough for this optional hole. Hide it or pick another layout."
            else:
                names = ", ".join(_name(slot, pid) for pid in sorted(slot.required))
                covers = any((set(slot.required) & set(p.people)) and crop_fits(p, slot.aspect) for p in usable)
                if slot.required and not covers:
                    warning = (warning + " " if warning else "") + f"Missing {names}. No unused photo contains them, so this hole stays empty."
                else:
                    warning = (warning + " " if warning else "") + "No remaining photo can fit this hole without cutting someone or repeating a photo."
            placements.append(Placement(slot.id, None, "empty" if not slot.optional else "hidden", [], warning.strip(), 0))
            continue
        used.add(photo_i)
        scored = detail[i][photo_i]
        if scored is None:
            placements.append(Placement(slot.id, None, "empty", [], "No remaining photo can fit this hole.", 0))
            continue
        score, kind, missing = scored
        photo = usable[photo_i]
        bits = []
        conflict = _count_conflict(slot)
        if conflict:
            bits.append(conflict)
            kind = "partial"
        if missing:
            bits.append("Partial match: missing " + ", ".join(missing))
            kind = "partial"
        if photo.ambiguous & (slot.required & photo.people):
            bits.append("Partial match: this face is very similar to a sibling, confirm who it is.")
            kind = "partial"
        if photo.low_res:
            bits.append("This photo is below 300 dpi at the hole size.")
        if not photo.event_ok:
            bits.append("This photo may be from a different event.")
        if photo.face_too_small:
            bits.append("A face in this photo is too small to identify.")
        if slot.look not in ("", "both") and photo.look not in (slot.look, "both", ""):
            bits.append(f"Look mismatch: hole wants {slot.look}, photo is {photo.look}.")
        if (i, photo_i) in least_bad:
            bits.append("Least-bad fill: " + (least_bad[(i, photo_i)] or "the photo does not pass the fill checks") + ".")
            kind = "partial"
        if photo.spare:
            bits.append(SPARE_NOTE)
            kind = "partial"
        if slot.unchecked_roles:
            bits.append("Not checked: " + ", ".join(slot.unchecked_roles) + " (nobody registered for this role); face count only.")
        if not bits and kind == "exact":
            bits.append("")
        placements.append(Placement(slot.id, photo.id, kind, missing, " ".join(b for b in bits if b).strip(), score))
    # Suggestion when there are fewer usable photos than holes.
    if slots and len(usable) < len(slots):
        for place in placements:
            if place.photo_id is None:
                extra = f"Only {len(usable)} usable photo(s) for {len(slots)} holes. Choose a smaller template. Photos are not repeated."
                place.warning = (place.warning + " " + extra).strip()
    return placements


def guard_swap(assignments: dict[str, str | None], slot_id: str, photo_id: str, *, allow_swap: bool) -> tuple[str, str | None]:
    """Block a duplicate placement, or name the other slot to exchange with."""
    other = next((sid for sid, pid in assignments.items() if pid == photo_id and sid != slot_id), None)
    if other and not allow_swap:
        return "block", other
    if other and allow_swap:
        return "swap", other
    return "ok", None
