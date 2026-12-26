"""Quality gate for a generated sample album.

The archetype name has to match the frames that were drawn.

* full_bleed is one photograph inset by at most 5 mm (59 px at 300 dpi) on
  every side. That is the lab-safe trim, not an ivory mat. Ivory above 0.08
  of the canvas fails the name.
* fold_span is one photograph that runs off the top and bottom (and the
  sides) and crosses the fold. Any ivory margin fails the name.
* pair, hero_companion and mixed_pair have 2 photographs. strip, feature,
  compound, capsule, mixed_feature and documentary have at least 3.
* title, hero_quiet and panorama are not spread types.
* A crop that slices a head, the hair crown, or a torso that is inside the
  source file fails.
* Each half of the sheet is at least 0.40 covered. Multi-photo ivory is at
  most 0.36, which is the even mat around two standing portraits. An album
  of fewer than 3 spreads is incomplete, not a pass.
"""
from __future__ import annotations

from app.placement import hair_crown_y, mask_contains, primary_faces, visually_same
from app.template_library.album_fill import MIN_ALBUM, balanced, crop_cuts_person, page_fractions, sample_album, same_view
from app.template_library.cast import SAME_SUBJECT, _pool
from app.template_library.preview_render import plan_spread
from app.template_library.print_spec import canvas_pixels
from app.template_library.spread_library import build_spread
from app.template_library.subject_tags import covers

LOOK_PALETTES = {
    "traditional": ("full_bleed", "pair", "feature", "compound"),
    "candid": ("fold_span", "strip", "hero_companion", "documentary", "capsule"),
    "traditional_candid": ("mixed_pair", "mixed_feature", "capsule", "full_bleed"),
}
FOLD_HEROES = {"full_bleed", "fold_span"}
_MIN_PHOTOS = {
    "full_bleed": 1,
    "fold_span": 1,
    "contain": 1,
    "pair": 2,
    "hero_companion": 2,
    "mixed_pair": 2,
    "feature": 3,
    "mixed_feature": 3,
    "compound": 3,
    "strip": 3,
    "capsule": 3,
    "documentary": 3,
    "circle_pair": 2,
    "page_pair": 2,
    "page_trio": 3,
}
_BANNED = {"title", "hero_quiet", "panorama"}


def _name_matches(name: str, slots, width: int, height: int) -> str | None:
    if name in _BANNED or name not in _MIN_PHOTOS:
        return f"banned archetype {name}"
    count = len(slots)
    need = _MIN_PHOTOS[name]
    if name in {"full_bleed", "fold_span", "pair", "hero_companion", "mixed_pair"} and count != need:
        return f"{name} has {count} photos"
    if need >= 3 and count < need:
        return f"{name} has {count} photos"
    if name in {"page_pair", "page_trio"}:
        if name == "page_pair" and count != 2:
            return f"page_pair has {count} photos"
        if name == "page_trio" and count < 3:
            return f"page_trio has {count} photos"
        if width >= height:
            mid = width / 2
            sides = {0 if slot.x + slot.w / 2 < mid else 1 for slot in slots}
        else:
            mid = height / 2
            sides = {0 if slot.y + slot.h / 2 < mid else 1 for slot in slots}
        if sides != {0, 1}:
            return f"{name} does not use both pages"
        return None
    if name == "circle_pair":
        if count != 2:
            return f"circle_pair has {count} photos"
        shapes = [((slot.metadata or {}).get("mask") or {}).get("shape") for slot in slots]
        if "circle" not in shapes:
            return "circle_pair has no circle"
        circle = next(slot for slot in slots if ((slot.metadata or {}).get("mask") or {}).get("shape") == "circle")
        if min(circle.w, circle.h) < 0.5 * min(width, height):
            return "circle is a small stamp"
        return None
    if name == "contain":
        if count != 1:
            return f"contain has {count} photos"
        slot = slots[0]
        reaches = slot.x <= 59 and slot.y <= 59 and width - (slot.x + slot.w) <= 59 and height - (slot.y + slot.h) <= 59
        if reaches:
            return "contain is labelled like a full bleed"
        return None
    if name == "full_bleed":
        slot = slots[0]
        if slot.x > 59 or slot.y > 59 or width - (slot.x + slot.w) > 59 or height - (slot.y + slot.h) > 59:
            return "full_bleed is boxed in ivory"
    if name == "fold_span":
        slot = slots[0]
        if slot.x > 4 or slot.y > 4 or width - (slot.x + slot.w) > 4 or height - (slot.y + slot.h) > 4:
            return "fold_span does not bleed to the edge"
        if width >= height:
            mid = width / 2
            if not (slot.x + 80 < mid < slot.x + slot.w - 80):
                return "fold_span misses the fold"
        else:
            mid = height / 2
            if not (slot.y + 80 < mid < slot.y + slot.h - 80):
                return "fold_span misses the fold"
    return None


def _mask_points(photo):
    points = []
    for face in primary_faces(photo["faces"]):
        crown = hair_crown_y(face)
        if crown is None:
            return None
        points.extend(
            (
                (face.x + face.w / 2, crown),
                (face.x, face.y),
                (face.x2, face.y),
                (face.x, face.y2),
                (face.x2, face.y2),
            )
        )
    return points


def evaluate_spread(event: str, look: str, orientation: str, size: str, index: int) -> list[str]:
    template = build_spread(event, look, orientation, size, index)
    failures = []
    if not template.slots:
        return ["empty spread"]
    if any(slot.metadata.get("needs_photo") or not slot.metadata.get("preview_photo") for slot in template.slots):
        failures.append("empty frame")
    width, height = canvas_pixels(size, orientation)
    name = template.slots[0].metadata.get("archetype") or ""
    mismatch = _name_matches(name, template.slots, width, height)
    if mismatch:
        failures.append(mismatch)
    chapters = {slot.metadata.get("chapter") for slot in template.slots}
    if len(chapters) != 1:
        failures.append(f"mixed chapters {chapters}")
    ids = []
    placed = plan_spread(template)
    if len(placed) != len(template.slots):
        failures.append("empty frame")
    for item in placed:
        if item.get("needs_photo") or not item.get("photo"):
            failures.append("empty frame")
            continue
        photo = item["photo"]
        slot = item["slot"]
        ids.append(photo["id"])
        required = tuple(slot.metadata.get("required_subjects") or ())
        if required and not covers(photo["id"], required):
            failures.append(f"subject {photo['id']} missing {required}")
        crop = item["crop"]
        if crop_cuts_person(photo, crop) and not (slot.metadata or {}).get("contain"):
            failures.append(f"body cut {photo['id']}")
            continue
        from app.template_library.object_fit import (
            PRINT_DPI,
            box_inside,
            effective_dpi,
            margin_fraction,
            needs_whole_object,
            subject_box,
        )

        if not photo["faces"] and (slot.metadata or {}).get("contain"):
            box = subject_box(photo["id"], photo["image"])
            if not box_inside(crop, box):
                failures.append(f"subject clipped {photo['id']}")
            else:
                inset = 0.92 if item.get("shape") == "circle" else 0.90
                edge = (1 - inset) / 2
                image = photo["image"]
                left = edge + inset * (box[0] / max(1, image.width))
                top = edge + inset * (box[1] / max(1, image.height))
                right = edge + inset * ((image.width - box[0] - box[2]) / max(1, image.width))
                bottom = edge + inset * ((image.height - box[1] - box[3]) / max(1, image.height))
                if min(left, top, right, bottom) < 0.039:
                    failures.append(f"subject margin {photo['id']}")
        if (slot.metadata or {}).get("contain"):
            inset = 0.92 if item.get("shape") == "circle" else 0.90
            drawn = min((slot.w * inset) / max(1, photo["image"].width), (slot.h * inset) / max(1, photo["image"].height))
            dpi = PRINT_DPI / drawn if drawn else 0
            if dpi < PRINT_DPI - 0.5:
                failures.append(f"dpi {photo['id']} {dpi:.0f}")
        if (slot.metadata or {}).get("contain"):
            continue
        points = _mask_points(photo)
        if photo["faces"] and points is None:
            failures.append(f"no hair crown {photo['id']}")
            continue
        aspect = slot.w / max(1, slot.h)
        shape = item["shape"]
        for px, py in points:
            if not (crop.x <= px <= crop.x + crop.w and crop.y <= py <= crop.y + crop.h):
                failures.append(f"body cut {photo['id']}")
                break
            sx = (px - crop.x) / max(1, crop.w)
            sy = (py - crop.y) / max(1, crop.h)
            if not mask_contains(shape, sx, sy, aspect=aspect):
                failures.append(f"body outside mask {photo['id']}")
                break
    if len(ids) != len(set(ids)):
        failures.append("duplicate photo")
    fake = [{"rect": (slot.x, slot.y, slot.w, slot.h), "archetype": name} for slot in template.slots]
    first, second, empty = page_fractions(fake, width, height)
    if not balanced(fake, width, height) and name != "contain":
        failures.append(f"unbalanced {first:.2f}/{second:.2f} empty {empty:.2f}")
    return failures


def album_report(event: str, look: str, orientation: str, size: str = "15x28") -> list[dict]:
    width, height = canvas_pixels(size, orientation)
    rows = []
    seen_subjects: set[str] = set()
    previous = None
    album = sample_album(event, look, width, height)
    complete = len(album) >= MIN_ALBUM
    by_id = {photo["id"]: photo for photo in _pool()}
    seen_photos = []
    for index, _placed in album:
        failures = evaluate_spread(event, look, orientation, size, index)
        template = build_spread(event, look, orientation, size, index)
        name = template.slots[0].metadata.get("archetype") if template.slots else ""
        if previous is not None and name == previous:
            failures.append("adjacent archetype")
        ids = [slot.metadata.get("preview_photo") for slot in template.slots]
        if len([item for item in ids if item]) != len(set(item for item in ids if item)):
            failures.append("album duplicate")
        for photo_id in ids:
            if not photo_id:
                continue
            photo = by_id.get(photo_id)
            if photo is not None and any(same_view(photo, prev) for prev in seen_photos):
                failures.append("album duplicate")
            subject = SAME_SUBJECT.get(photo_id)
            if subject and subject in seen_subjects:
                failures.append("album duplicate")
            if photo is not None:
                seen_photos.append(photo)
            if subject:
                seen_subjects.add(subject)
        previous = name
        if not complete:
            failures.append("album incomplete")
        rows.append(
            {
                "event": event,
                "look": look,
                "orientation": orientation,
                "index": index,
                "archetype": name,
                "photos": len(template.slots),
                "chapter": template.slots[0].metadata.get("chapter") if template.slots else "",
                "empty": None,
                "assets": ids,
                "failures": failures,
                "pass": not failures,
                "album_spreads": len(album),
            }
        )
    return rows
