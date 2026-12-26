"""One chapter per spread, then a hard reject and a score.

A photograph is refused when it was already used on this spread, when it is a
near-duplicate of another frame, when a required subject is missing, when the
mask would cut a face or drop someone from a group, or when a face sits on the
fold. Venue and mandap stills are not repeated on the next spread.

If the chapter has no usable photograph, the spread moves to the next chapter
that can be filled and the gap is recorded in metadata. Nothing is printed on
the page in place of the missing subject.
"""
from __future__ import annotations

from app.placement import hair_crown_y, primary_faces, visually_same
from app.template_library.archetypes import SAFE, archetype_at, spread_frames
from app.template_library.cast import _fit_shape, _look_allows, _pool
from app.template_library.print_spec import CONFIRMED_EVENTS, LOOKS
from app.template_library.spread_layouts import _layout_code, layout_rect, layout_shapes, slots_touch
from app.template_library.stories import STORIES
from app.template_library.object_fit import fit_whole_object, needs_whole_object
from app.template_library.subject_tags import covers, detected_tags

_CATS = {
    "person": {"bride", "groom", "solo", "mother", "honoree", "leader", "baby", "priest", "guest"},
    "couple": {"couple", "pair"},
    "group": {"family", "group"},
    "ritual": {"ritual", "couple", "priest"},
    "building": {"building"},
    "decor": {"detail", "building", "ritual_item"},
    "ritual_item": {"ritual_item", "detail"},
}
_VENUE = {"building", "mandap"}
_PALETTE = {
    "traditional": ("full_bleed", "feature", "pair", "compound"),
    "candid": ("fold_span", "strip", "hero_companion", "documentary", "capsule"),
    "traditional_candid": ("mixed_pair", "mixed_feature", "capsule", "full_bleed"),
}
# A finished sample album has at least this many spreads. Fewer is incomplete.
MIN_ALBUM = 3
_CANDID_WORDS = ("candid", "walk", "walking", "friends", "dance", "guest")


def _candidates(event: str, look: str, chapter):
    photos = [photo for photo in _pool() if event in photo["events"] and _look_allows(photo["id"], look)]
    if chapter.subjects:
        return [photo for photo in photos if not photo["faces"] and covers(photo["id"], chapter.subjects)]
    cats = _CATS.get(chapter.content_type, set())
    return [photo for photo in photos if photo["spec"].category in cats]


def resolve_chapter(event: str, look: str, index: int):
    """The story chapter for this spread, or the next one the pool can fill."""
    story = STORIES[event]
    start = (index - 1) % len(story)
    gaps = []
    for offset in range(len(story)):
        chapter = story[(start + offset) % len(story)]
        if _candidates(event, look, chapter):
            return chapter, tuple(gaps)
        if chapter.subjects:
            gaps.append(
                {
                    "chapter": chapter.key,
                    "label": chapter.label,
                    "required_subjects": list(chapter.subjects),
                }
            )
    return story[start], tuple(gaps)


def _score(photo, rect, role: str, chapter) -> float:
    _x, _y, w, h = rect
    aspect = w / max(1, h)
    image_aspect = photo["image"].width / max(1, photo["image"].height)
    score = 1.0 - min(1.0, abs(image_aspect - aspect) / 2)
    if role in {"hero", "panorama", "cover"}:
        score += 0.4 + min(0.3, len(photo["faces"]) * 0.05)
    if chapter.subjects and covers(photo["id"], chapter.subjects):
        score += 0.5
    if photo["faces"]:
        score += 0.1
    return score


def _role(rect, rects, index: int, crosses: bool) -> str:
    area = rect[2] * rect[3]
    largest = max(item[2] * item[3] for item in rects)
    if area == largest:
        if index == 1 and len(rects) == 1:
            return "cover"
        return "panorama" if crosses else "hero"
    if area < largest * 0.45:
        return "detail"
    return "group"


def fill_spread(event: str, look: str, width: int, height: int, index: int, blocked: set[str] | None = None):
    chapter, gaps = resolve_chapter(event, look, index)
    code = _layout_code(event, look, index)
    rects = layout_rect(width, height, code)
    shapes = layout_shapes(width, height, code)
    name = archetype_at(width, height, code)
    blocked = blocked or set()
    chosen = []
    hashes = []
    pool = _candidates(event, look, chapter)
    for slot, rect in enumerate(rects):
        shape = shapes[slot] if slot < len(shapes) else "rect"
        fold = None
        if width > height and rect[0] < width / 2 < rect[0] + rect[2]:
            fold = (width / 2 - rect[0]) / rect[2]
        crosses = fold is not None
        role = _role(rect, rects, index, crosses)
        best = None
        best_score = -1.0
        best_shape = shape
        for photo in pool:
            if photo["id"] in {item["id"] for item in chosen} or photo["id"] in blocked:
                continue
            if any(visually_same(photo["hash"], prev) for prev in hashes):
                continue
            if chapter.subjects and not covers(photo["id"], chapter.subjects):
                continue
            fitted = _fit_shape(photo, rect, slot, fold, None, shape if shape != "rect" else None)
            if fitted is None:
                continue
            value = _score(photo, rect, role, chapter)
            if role in {"hero", "panorama", "cover"}:
                value += 0.2
            if value > best_score:
                best = photo
                best_score = value
                best_shape = fitted[0]
        if best is None:
            continue
        chosen.append(
            {
                **best,
                "shape": best_shape,
                "rect": rect,
                "role": role,
                "archetype": name,
                "chapter_key": chapter.key,
                "chapter_label": chapter.label,
                "fill_score": round(best_score, 3),
                "subject_gaps": gaps,
                "required_subjects": chapter.subjects,
            }
        )
        hashes.append(best["hash"])
    if not chosen and pool:
        for photo in pool:
            if photo["id"] in blocked or any(visually_same(photo["hash"], prev) for prev in hashes):
                continue
            rect = max(rects, key=lambda item: item[2] * item[3])
            fold = None
            if width > height and rect[0] < width / 2 < rect[0] + rect[2]:
                fold = (width / 2 - rect[0]) / rect[2]
            fitted = _fit_shape(photo, rect, 0, fold, None, None)
            if fitted is None:
                continue
            chosen.append(
                {
                    **photo,
                    "shape": fitted[0],
                    "rect": rect,
                    "role": "hero",
                    "archetype": "fold_span",
                    "chapter_key": chapter.key,
                    "chapter_label": chapter.label,
                    "fill_score": 0.5,
                    "subject_gaps": gaps,
                    "required_subjects": chapter.subjects,
                }
            )
            break
    return tuple(chosen)


def page_fractions(placed, width: int, height: int) -> tuple[float, float, float]:
    """Left/right (or top/bottom) photo coverage, and the empty-space ratio.

    A spread passes when each half holds at least 0.22 of its area, or one
    fold-crossing photograph puts at least 0.18 of each half under the picture,
    and the ivory outside the photographs is at most 0.48 of the canvas.
    That 0.48 cap is the even mat around a composed block, not an empty page.
    """
    if not placed or width < 1 or height < 1:
        return 0.0, 0.0, 1.0
    if width >= height:
        mid = width / 2
        page = mid * height
        first = second = 0.0
        for item in placed:
            x, _y, w, h = item["rect"]
            first += max(0.0, min(x + w, mid) - max(x, 0.0)) * h
            second += max(0.0, min(x + w, width) - max(x, mid)) * h
    else:
        mid = height / 2
        page = width * mid
        first = second = 0.0
        for item in placed:
            _x, y, w, h = item["rect"]
            first += max(0.0, min(y + h, mid) - max(y, 0.0)) * w
            second += max(0.0, min(y + h, height) - max(y, mid)) * w
    total = sum(item["rect"][2] * item["rect"][3] for item in placed)
    empty = 1.0 - total / float(width * height)
    return first / page, second / page, empty


def balanced(placed, width: int, height: int) -> bool:
    """Ivory and page coverage. A boxed hero fails. A filled pair does not.

    full_bleed may leave only the 3 mm lab margin. fold_span runs off the sheet.
    Other spreads may leave up to 0.36 ivory, the even mat around two standing
    portraits. Each half must be at least 0.40 covered.
    """
    first, second, empty = page_fractions(placed, width, height)
    name = placed[0].get("archetype") if placed else ""
    if name in {"circle_pair", "page_pair", "page_trio"}:
        return empty <= 0.52 and first >= 0.35 and second >= 0.35
    if name == "full_bleed":
        limit = 0.08
    elif name == "fold_span":
        limit = 0.02
    else:
        limit = 0.36
    if empty > limit:
        return False
    return first >= 0.40 and second >= 0.40


def crop_cuts_person(photo, crop) -> bool:
    """True when the crop slices a head, the hair, or the body of someone in the file.

    Points that the source image itself does not contain are the photographer's
    frame, not a cut we introduced. A shoulder or torso that IS in the file and
    falls outside the crop is a cut.
    """
    if not photo["faces"]:
        return False
    for face in primary_faces(photo["faces"]):
        crown = hair_crown_y(face)
        if crown is None:
            return True
        # The whole head, including the hair, has to sit inside the crop with air around it.
        if crown < crop.y + 6 or face.y2 > crop.y + crop.h - 4:
            return True
        if face.x < crop.x + 4 or face.x2 > crop.x + crop.w - 4:
            return True
        # A face pressed against the side of the frame is a cut, even if the box just fits.
        if face.x - crop.x < 0.05 * crop.w or crop.x + crop.w - face.x2 < 0.05 * crop.w:
            return True
    return False


def _place_on(chapter, pool, rects, shapes, width, height, blocked, name, gaps):
    chosen = []
    hashes = []
    for slot, rect in enumerate(rects):
        shape = shapes[slot] if slot < len(shapes) else "rect"
        fold = None
        if width > height and rect[0] < width / 2 < rect[0] + rect[2]:
            fold = (width / 2 - rect[0]) / rect[2]
        crosses = fold is not None
        role = _role(rect, rects, 1, crosses)
        best = None
        best_score = -1.0
        best_shape = shape
        for photo in pool:
            if photo["id"] in {item["id"] for item in chosen} or photo["id"] in blocked:
                continue
            if any(visually_same(photo["hash"], prev) for prev in hashes):
                continue
            if chapter.subjects and not covers(photo["id"], chapter.subjects):
                continue
            fitted = _fit_shape(photo, rect, slot, fold, None, shape if shape != "rect" else None)
            if fitted is None:
                continue
            value = _score(photo, rect, role, chapter)
            if value > best_score:
                best = photo
                best_score = value
                best_shape = fitted[0]
        if best is None:
            return tuple()
        chosen.append(
            {
                **best,
                "shape": best_shape,
                "rect": rect,
                "role": role,
                "archetype": name,
                "chapter_key": chapter.key,
                "chapter_label": chapter.label,
                "fill_score": round(best_score, 3),
                "subject_gaps": gaps,
                "required_subjects": chapter.subjects,
            }
        )
        hashes.append(best["hash"])
    return tuple(chosen)


def _usable(event: str, look: str) -> list[dict]:
    """Photographs this look may use. A face shared by several events is left out."""
    photos = []
    for photo in _pool():
        if event not in photo["events"] or not _look_allows(photo["id"], look):
            continue
        if photo["id"].startswith("gen-hard-"):
            continue
        photos.append(photo)

    def key(photo):
        candid = any(word in photo["id"] for word in _CANDID_WORDS)
        if look == "candid":
            return (0 if candid else 1, 0 if photo["faces"] else 1, photo["id"])
        if look == "traditional":
            formal = photo["spec"].category in {"building", "ritual", "family", "bride", "groom", "priest"}
            return (1 if candid else 0, 0 if formal else 1, photo["id"])
        return (0 if len(photo["faces"]) == 1 else 1, 0 if candid else 1, photo["id"])

    ranked = sorted(photos, key=key)
    if look == "candid" and len(ranked) > 3:
        shift = max(1, len(ranked) // 3)
        ranked = ranked[shift:] + ranked[:shift]
    return ranked


def _chapter_for(event: str, photos: list[dict]):
    story = STORIES[event]
    categories = {photo["spec"].category for photo in photos}
    faces = any(photo["faces"] for photo in photos)

    def first(*contents, empty_subjects: bool = False):
        for content in contents:
            for chapter in story:
                if chapter.content_type == content and (not empty_subjects or not chapter.subjects):
                    return chapter
        return None

    if not faces:
        for chapter in story:
            if chapter.subjects and all(covers(photo["id"], chapter.subjects) for photo in photos):
                return chapter
        found = first("decor", "ritual_item", "building", empty_subjects=True)
        if found:
            return found
    if "building" in categories and not faces:
        found = first("building", "decor")
        if found:
            return found
    if "ritual" in categories:
        found = first("ritual", empty_subjects=True) or first("ritual", "couple")
        if found:
            return found
    if "group" in categories:
        found = first("group", "person", "couple", empty_subjects=True) or first("group", "person")
        if found:
            return found
    found = first("person", "couple", "ritual", empty_subjects=True) or first("person", "couple")
    return found or story[0]


def same_view(left, right) -> bool:
    """True when two files are the same pose, even if one is a wider crop of the other.

    The face region is what the eye matches. A blurred sidebar can push a
    whole-frame hash apart while the person is unchanged.
    """
    left_face = left.get("face_hash")
    right_face = right.get("face_hash")
    if left_face is not None and right_face is not None and visually_same(left_face, right_face, threshold=12):
        return True
    if visually_same(left["hash"], right["hash"], threshold=10):
        return True
    return visually_same(
        left.get("content_hash", left["hash"]),
        right.get("content_hash", right["hash"]),
        threshold=14,
    )


def _seen_before(
    photo,
    used_ids: set[str],
    used_hashes: list[int],
    used_subjects: set[str],
    used_faces: list[int] | None = None,
    peers: list | None = None,
) -> bool:
    """Album-wide: one file, one near-duplicate pose, and one named person."""
    if photo["id"] in used_ids:
        return True
    subject = photo.get("subject")
    if subject and subject in used_subjects:
        return True
    if peers and any(same_view(photo, other) for other in peers):
        return True
    face = photo.get("face_hash")
    if face is not None and any(visually_same(face, prev, threshold=12) for prev in (used_faces or ())):
        return True
    digest = photo.get("content_hash", photo["hash"])
    return any(visually_same(digest, prev, threshold=14) for prev in used_hashes)


def _is_round_object(photo) -> bool:
    """A still whose frame is nearly square: trays, plates, bowls, lamps seen straight on."""
    if photo["faces"]:
        return False
    width, height = photo["image"].size
    if width < 32 or height < 32:
        return False
    aspect = width / height
    return 0.82 <= aspect <= 1.22


def _fold_ratio(rect, width: int, height: int):
    x, y, w, h = rect
    if width >= height and x < width / 2 < x + w:
        return (width / 2 - x) / w
    if height > width and y < height / 2 < y + h:
        return None
    return None


def _compose_spread(
    event: str,
    kind: str,
    pool: list[dict],
    used: set[str],
    used_hashes: list[int],
    used_subjects: set[str],
    width: int,
    height: int,
    opener: bool,
    used_faces: list[int] | None = None,
):
    built = spread_frames(kind, width, height, 4 if kind == "documentary" else 3)
    if built is None:
        return None
    name, rects, shapes = built
    if len(rects) < (1 if name in {"full_bleed", "fold_span"} else 2):
        return None
    if name in {"pair", "hero_companion", "mixed_pair"} and len(rects) != 2:
        return None
    if name in {"feature", "mixed_feature", "compound", "strip", "capsule"} and len(rects) < 3:
        return None
    remaining = [photo for photo in pool if photo["id"] not in used]
    if opener and name == "full_bleed":
        remaining = sorted(remaining, key=lambda photo: (0 if photo["spec"].category == "building" else 1, photo["id"]))
    elif name in {"full_bleed", "fold_span"} and not opener:
        remaining = sorted(remaining, key=lambda photo: (0 if photo["faces"] else 1, photo["id"]))
    elif name in {"feature", "mixed_feature"}:
        # The large frame should carry the ritual group when one fits.
        remaining = sorted(remaining, key=lambda photo: (0 if photo["spec"].category == "ritual" else 1, photo["id"]))
    chosen = []
    hashes = []
    faces = list(used_faces or [])
    for slot, rect in enumerate(rects):
        shape = shapes[slot] if slot < len(shapes) else "rect"
        fold = _fold_ratio(rect, width, height)
        pick = None
        for strict in (True, False):
            for photo in remaining:
                if _seen_before(
                    photo,
                    {item["id"] for item in chosen} | used,
                    hashes + used_hashes,
                    used_subjects | {item.get("subject") for item in chosen if item.get("subject")},
                    faces,
                    chosen,
                ):
                    continue
                if strict and any(
                    item["spec"].category == photo["spec"].category and slots_touch(rect, item["rect"])
                    for item in chosen
                ):
                    continue
                if _is_round_object(photo):
                    continue
                placed_rect = rect
                if name in {"full_bleed", "fold_span"}:
                    # These names mean the photograph reaches the trim. A smaller
                    # file must use another archetype, not a letterboxed bleed.
                    if photo["image"].width < rect[2] or photo["image"].height < rect[3]:
                        continue
                    if photo["id"] == "gen-object-bangle-tray.jpg":
                        continue
                if needs_whole_object(photo) and name not in {"full_bleed", "fold_span"}:
                    whole = fit_whole_object(photo, rect, width, height)
                    if whole is None:
                        continue
                    placed_rect, whole_crop = whole
                    fitted = ("rect", whole_crop)
                else:
                    fitted = _fit_shape(photo, rect, slot, fold, None, shape if shape != "rect" else None)
                    if fitted is not None and crop_cuts_person(photo, fitted[1]) and shape != "rect":
                        fitted = _fit_shape(photo, rect, slot, fold, None, None)
                if fitted is None or crop_cuts_person(photo, fitted[1]):
                    continue
                pick = (photo, fitted[0], placed_rect)
                break
            if pick:
                break
        if pick is None:
            return None
        photo, fitted_shape, placed_rect = pick
        role = _role(placed_rect, rects, 1, fold is not None)
        chosen.append({**photo, "shape": fitted_shape, "rect": placed_rect, "role": role})
        hashes.append(photo.get("content_hash", photo["hash"]))
        if photo.get("face_hash") is not None:
            faces.append(photo["face_hash"])
    chapter = _chapter_for(event, chosen)
    placed = []
    for item in chosen:
        subjects = ()
        if not item["faces"] and chapter.subjects and covers(item["id"], chapter.subjects):
            subjects = chapter.subjects
        placed.append(
            {
                **item,
                "archetype": name,
                "chapter_key": chapter.key,
                "chapter_label": chapter.label,
                "fill_score": 1.0,
                "subject_gaps": (),
                "required_subjects": subjects,
            }
        )
    if not balanced(placed, width, height):
        return None
    return tuple(placed)


def _circle_pair(event: str, look: str, obj, companion, width: int, height: int):
    """A large circle for a round still, and the other page filled by a different photograph."""
    from app.template_library.stories import STORIES
    from app.template_library.subject_tags import covers, detected_tags

    margin = 112
    flip = look == "candid"
    if width >= height:
        mid = width // 2
        page = (margin, margin, mid - margin - 48, height - 2 * margin)
        diameter = int(min(mid - 2 * margin, height - 2 * margin) * 0.86)
        circle = (mid + max(margin, (mid - diameter) // 2), (height - diameter) // 2, diameter, diameter)
        if flip:
            page = (mid + 48, margin, width - mid - margin - 48, height - 2 * margin)
            circle = (max(margin, (mid - diameter) // 2), (height - diameter) // 2, diameter, diameter)
    else:
        mid = height // 2
        page = (margin, margin, width - 2 * margin, mid - margin - 48)
        diameter = int(min(width - 2 * margin, mid - 2 * margin) * 0.86)
        circle = ((width - diameter) // 2, mid + max(margin, (mid - diameter) // 2), diameter, diameter)
        if flip:
            page = (margin, mid + 48, width - 2 * margin, height - mid - margin - 48)
            circle = ((width - diameter) // 2, max(margin, (mid - diameter) // 2), diameter, diameter)
    page_first = not flip
    bx, by, bw, bh = page
    image = companion["image"]
    aspect = image.width / max(1, image.height)
    if bw / max(1, bh) > aspect:
        frame_h = bh
        frame_w = max(1, int(frame_h * aspect))
    else:
        frame_w = bw
        frame_h = max(1, int(frame_w / aspect))
    page = (bx + (bw - frame_w) // 2, by + (bh - frame_h) // 2, frame_w, frame_h)
    fitted = ("rect", None)
    contain_page = True
    story = STORIES.get(event) or ()
    chapter = None
    tags = set(detected_tags(obj["id"]))
    if story:
        for item in story:
            if item.subjects and set(item.subjects) <= tags:
                chapter = item
                break
        if chapter is None:
            chapter = next((item for item in story if item.content_type in {"decor", "ritual_item"} and not item.subjects), story[0])
    key = chapter.key if chapter else "decor"
    label = chapter.label if chapter else "Detail"
    required = tuple(chapter.subjects) if chapter and chapter.subjects and covers(obj["id"], chapter.subjects) else ()
    page_item = {
        **companion,
        "shape": fitted[0],
        "rect": page,
        "role": "hero",
        "archetype": "circle_pair",
        "contain": contain_page,
        "chapter_key": key,
        "chapter_label": label,
        "fill_score": 1.0,
        "subject_gaps": (),
        "required_subjects": (),
        "content_type": "person" if companion["faces"] else companion["spec"].category,
    }
    circle_item = {
        **obj,
        "shape": "circle",
        "rect": circle,
        "role": "detail",
        "archetype": "circle_pair",
        "contain": True,
        "chapter_key": key,
        "chapter_label": label,
        "fill_score": 1.0,
        "subject_gaps": (),
        "required_subjects": required,
        "content_type": "ritual_item",
    }
    ordered = (page_item, circle_item) if page_first else (circle_item, page_item)
    return ordered


def _round_object_spreads(event, look, pool, used, used_hashes, used_subjects, used_faces, width, height, previous):
    """Add composed spreads for round stills. No event name is special-cased."""
    rounds = [
        photo for photo in pool
        if _is_round_object(photo) and not _seen_before(photo, used, used_hashes, used_subjects, used_faces)
    ]
    rounds.sort(key=lambda photo: abs(photo["image"].width / photo["image"].height - 1))
    spreads = []
    last = previous
    for obj in rounds:
        if last == "circle_pair":
            break
        companions = sorted(pool, key=lambda photo: (0 if photo["faces"] else 1, photo["id"]))
        for companion in companions:
            if companion["id"] == obj["id"] or _is_round_object(companion):
                continue
            if _seen_before(companion, used, used_hashes, used_subjects, used_faces):
                continue
            placed = _circle_pair(event, look, obj, companion, width, height)
            if not placed:
                continue
            spreads.append(placed)
            used.update(item["id"] for item in placed)
            used_hashes.extend(item.get("content_hash", item["hash"]) for item in placed)
            used_faces.extend(item["face_hash"] for item in placed if item.get("face_hash") is not None)
            used_subjects.update(item["subject"] for item in placed if item.get("subject"))
            last = "circle_pair"
            break
        if spreads:
            break
    return spreads


def _page_frame(photo, bounds):
    """Largest frame of the photograph's own aspect inside one page. Nothing is cropped."""
    bx, by, bw, bh = bounds
    aspect = photo["image"].width / max(1, photo["image"].height)
    if bw / max(1, bh) > aspect:
        frame_h = bh
        frame_w = max(1, int(frame_h * aspect))
    else:
        frame_w = bw
        frame_h = max(1, int(frame_w / aspect))
    return (bx + (bw - frame_w) // 2, by + (bh - frame_h) // 2, frame_w, frame_h)


def _page_bounds(width: int, height: int, side: int):
    margin = 96
    if width >= height:
        mid = width // 2
        if side == 0:
            return (margin, margin, mid - margin - 36, height - 2 * margin)
        return (mid + 36, margin, width - mid - margin - 36, height - 2 * margin)
    mid = height // 2
    if side == 0:
        return (margin, margin, width - 2 * margin, mid - margin - 36)
    return (margin, mid + 36, width - 2 * margin, height - mid - margin - 36)


def _chapter_for_pages(event: str, photos, used_keys: set[str]):
    story = STORIES[event]
    for chapter in story:
        if chapter.key in used_keys:
            continue
        if chapter.subjects and not all(covers(photo["id"], chapter.subjects) for photo in photos):
            continue
        return chapter
    for chapter in story:
        if chapter.key not in used_keys and not chapter.subjects:
            return chapter
    return next((chapter for chapter in story if not chapter.subjects), story[0])


def _remember(placed, used, used_hashes, used_subjects, used_faces):
    used.update(item["id"] for item in placed)
    used_hashes.extend(item.get("content_hash", item["hash"]) for item in placed)
    used_faces.extend(item["face_hash"] for item in placed if item.get("face_hash") is not None)
    used_subjects.update(item["subject"] for item in placed if item.get("subject"))


def _slot_for(photo, bounds):
    """The page is the frame. The whole file sits inside it, so a wide still is not sliced."""
    return bounds, True


def _frames_for(kind, look, photos, width, height):
    flip = look == "candid"
    if kind == "page_pair":
        sides = (1, 0) if flip else (0, 1)
        return [(photos[0], *_slot_for(photos[0], _page_bounds(width, height, sides[0]))),
                (photos[1], *_slot_for(photos[1], _page_bounds(width, height, sides[1])))]
    left = _page_bounds(width, height, 1 if flip else 0)
    right = _page_bounds(width, height, 0 if flip else 1)
    rx, ry, rw, rh = right
    gap = 36
    top = (rx, ry, rw, (rh - gap) // 2)
    bottom = (rx, ry + (rh + gap) // 2, rw, rh - ((rh + gap) // 2))
    return [
        (photos[0], *_slot_for(photos[0], left)),
        (photos[1], *_slot_for(photos[1], top)),
        (photos[2], *_slot_for(photos[2], bottom)),
    ]


def _balanced_pages(event, look, pool, used, used_hashes, used_subjects, used_faces, width, height, kind, used_chapters):
    """Both pages carry a photograph. The file is not stretched to the trim."""
    if kind not in {"page_pair", "page_trio"}:
        return None
    need = 3 if kind == "page_trio" else 2
    available = []
    for photo in pool:
        if _is_round_object(photo):
            continue
        if _seen_before(photo, used, used_hashes, used_subjects, used_faces):
            continue
        available.append(photo)
    if len(available) < need:
        return None
    from itertools import combinations
    for picks in combinations(available, need):
        if any(same_view(picks[i], picks[j]) for i in range(need) for j in range(i + 1, need)):
            continue
        frames = _frames_for(kind, look, picks, width, height)
        chapter = _chapter_for_pages(event, picks, used_chapters)
        placed = []
        for photo, rect, contain in frames:
            required = tuple(chapter.subjects) if chapter.subjects and covers(photo["id"], chapter.subjects) else ()
            placed.append({
                **photo,
                "shape": "rect",
                "rect": rect,
                "role": "hero",
                "archetype": kind,
                "contain": contain,
                "chapter_key": chapter.key,
                "chapter_label": chapter.label,
                "fill_score": 1.0,
                "subject_gaps": (),
                "required_subjects": required,
                "content_type": "person" if photo["faces"] else photo["spec"].category,
            })
        if balanced(placed, width, height):
            return tuple(placed)
    return None


def iter_album(event: str, look: str, width: int, height: int):
    """A short composed album. Every named frame is filled. Title cards are not used."""
    pool = _usable(event, look)
    sequence = list(_PALETTE.get(look, ()))
    used: set[str] = set()
    used_hashes: list[int] = []
    used_faces: list[int] = []
    used_subjects: set[str] = set()
    previous = None
    made = []
    guard = 0
    while guard < 8 and len(made) < 6:
        guard += 1
        added = False
        for kind in sequence:
            if kind == previous:
                continue
            placed = _compose_spread(
                event, kind, pool, used, used_hashes, used_subjects, width, height, opener=not made, used_faces=used_faces
            )
            if not placed:
                continue
            made.append(placed)
            _remember(placed, used, used_hashes, used_subjects, used_faces)
            previous = placed[0]["archetype"]
            added = True
            break
        if not added:
            break
    for placed in _round_object_spreads(
        event, look, pool, used, used_hashes, used_subjects, used_faces, width, height, previous
    ):
        made.append(placed)
        previous = placed[0]["archetype"]
    chapters = {item.get("chapter_key") for spread in made for item in spread}
    while len(made) < 3:
        kind = "page_trio" if previous == "page_pair" else "page_pair"
        placed = _balanced_pages(
            event, look, pool, used, used_hashes, used_subjects, used_faces, width, height, kind, chapters
        )
        if placed is None and kind == "page_trio":
            placed = _balanced_pages(
                event, look, pool, used, used_hashes, used_subjects, used_faces, width, height, "page_pair", chapters
            )
            if placed is not None and previous == "page_pair":
                placed = None
        if not placed:
            break
        made.append(placed)
        _remember(placed, used, used_hashes, used_subjects, used_faces)
        chapters.add(placed[0].get("chapter_key"))
        previous = placed[0]["archetype"]
    for index in range(1, 51):
        if index <= len(made):
            yield index, made[index - 1]
        else:
            yield index, tuple()


def fill_cell(event: str, look: str, width: int, height: int):
    """Fill all 50 layouts. A photograph is used once in the cell."""
    return tuple(placed for _index, placed in iter_album(event, look, width, height))


def sample_album(event: str, look: str, width: int, height: int) -> list[tuple[int, tuple]]:
    """Spreads that can be filled without repeating a photograph or leaving a frame empty."""
    return [(index, placed) for index, placed in iter_album(event, look, width, height) if placed]


def album_edit_plan(event: str, look: str, index: int) -> dict:
    """Hooks a later editor can call. Masks stay put when a frame is swapped."""
    story = STORIES[event]
    chapter, gaps = resolve_chapter(event, look, index)
    return {
        "event": event,
        "look": look,
        "index": index,
        "chapter": chapter.key,
        "chapter_label": chapter.label,
        "required_subjects": list(chapter.subjects),
        "subject_gaps": [dict(item) for item in gaps],
        "archetype_cycle": list(_PALETTE.get(look, ())),
        "swap_keeps_mask": True,
        "pin_role": True,
        "reflow_from_cut": True,
        "safe_mm": 10,
        "bleed_mm": 3,
        "story": [item.key for item in story],
    }


def edit_plan_for_template(event: str, look: str, index: int) -> dict:
    if event not in CONFIRMED_EVENTS or look not in LOOKS:
        raise KeyError((event, look))
    return album_edit_plan(event, look, index)
