"""Filled album previews.

Print PSDs keep empty slots. These previews paste licensed-or-generated sample
photographs into the slots so a Gambit can be judged as a real album page.
Sources are listed in fixtures/spread_library/SOURCES.md.
"""
from __future__ import annotations

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from app.placement import fit_in_mask, mask_contains, mask_path, visually_same
from app.subject_detect import detect_faces_pil
from app.template_library.role_registry import roles_for
from app.template_library.spread_library import SpreadTemplate

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = ROOT / "fixtures" / "spread_library" / "sample_images"
FALLBACK_DIR = ROOT / "fixtures" / "spread_library" / "fallback_images"

EVENT_HERO = {
    "wedding": ("couple-muhurtham.jpg", "couple-candid.jpg"),
    "reception": ("reception-stage.jpg", "couple-candid.jpg"),
    "engagement": ("engagement-rings.jpg", "couple-candid.jpg"),
    "baby_shower": ("mother-maternity.jpg", "mother-maternity.jpg"),
    "valaikappu": ("valaikappu-bangles.jpg", "valaikappu-bangles.jpg"),
    "birthday": ("birthday-portrait.jpg", "birthday-cake.jpg"),
    "corporate": ("corporate-stage.jpg", "corporate-team.jpg"),
    "maternity": ("mother-maternity.jpg", "mother-maternity.jpg"),
    "retirement": ("retirement-honor.jpg", "retirement-honor.jpg"),
    "upanayanam": ("upanayanam-family.jpg", "upanayanam-family.jpg"),
    "housewarming": ("housewarming-door.jpg", "housewarming-door.jpg"),
    "anniversary": ("anniversary-couple.jpg", "anniversary-couple.jpg"),
    "annaprasanam": ("annaprasanam-rice.jpg", "baby-portrait.jpg"),
}

ROLE_FILE = {
    "bride": "bride-traditional.jpg",
    "groom": "groom-traditional.jpg",
    "priest": "priest-ritual.jpg",
    "birthday_person": "birthday-portrait.jpg",
    "expectant_mother": "mother-maternity.jpg",
    "infant": "baby-portrait.jpg",
    "vatu": "upanayanam-family.jpg",
    "retiree": "retirement-honor.jpg",
    "ceo": "corporate-stage.jpg",
    "keynote_speaker": "corporate-stage.jpg",
    "spouse_a": "anniversary-couple.jpg",
    "spouse_b": "anniversary-couple.jpg",
    "homeowner_a": "housewarming-door.jpg",
    "homeowner_b": "housewarming-door.jpg",
}


def _find(name: str) -> Path | None:
    for folder in (SAMPLE_DIR, FALLBACK_DIR):
        path = folder / name
        if path.exists():
            return path
    return None


@lru_cache(maxsize=64)
def _open_sample(name: str) -> Image.Image | None:
    path = _find(name)
    if path is None:
        return None
    with Image.open(path) as handle:
        return handle.convert("RGB")


# Each entry is one real photograph. A spread never uses the same file twice.
PHOTO_POOL: tuple[dict, ...] = (
    {"file": "bride-full-length.jpg", "roles": ("bride",), "events": ("wedding", "reception", "engagement")},
    {"file": "bride-traditional.jpg", "roles": ("bride",), "events": ("wedding", "reception", "engagement")},
    {"file": "bride-with-parents.jpg", "roles": ("bride", "bride_mother", "bride_father"), "events": ("wedding", "engagement")},
    {"file": "groom-full-length.jpg", "roles": ("groom",), "events": ("wedding", "reception", "engagement")},
    {"file": "groom-traditional.jpg", "roles": ("groom",), "events": ("wedding", "reception", "engagement")},
    {"file": "groom-with-parents.jpg", "roles": ("groom", "groom_mother", "groom_father"), "events": ("wedding", "reception")},
    {"file": "couple-muhurtham.jpg", "roles": ("bride", "groom"), "shots": ("ritual", "portrait"), "events": ("wedding",)},
    {"file": "couple-garland.jpg", "roles": ("bride", "groom", "friend", "friend_group", "priest"), "shots": ("ritual", "candid"), "events": ("wedding", "reception", "engagement")},
    {"file": "couple-walking.jpg", "roles": ("bride", "groom"), "shots": ("candid",), "events": ("wedding", "reception")},
    {"file": "couple-candid.jpg", "roles": ("bride", "groom"), "shots": ("candid",), "events": ("wedding", "reception", "engagement")},
    {"file": "parents-formal.jpg", "roles": ("bride", "groom", "bride_mother", "bride_father", "groom_mother", "groom_father", "mother", "father", "birthday_person"), "events": ("wedding", "reception", "birthday", "engagement")},
    {"file": "family-group.jpg", "roles": ("bride", "groom", "bride_father", "bride_mother", "groom_father", "groom_mother", "bride_sister", "bride_brother", "groom_sister", "groom_brother", "friend", "sibling", "relative", "vatu", "father", "mother", "homeowner_a", "homeowner_b", "children", "spouse_a", "spouse_b", "close_friend", "infant", "aunt", "uncle"), "events": ("wedding", "reception", "engagement", "birthday", "upanayanam", "anniversary", "housewarming", "annaprasanam", "valaikappu", "baby_shower")},
    {"file": "friends-candid.jpg", "roles": ("bride", "groom", "friend", "friend_group", "best_friend", "classmate_lead", "expectant_mother", "friend_of_mother"), "shots": ("candid",), "events": ("wedding", "birthday", "reception", "engagement", "baby_shower", "valaikappu")},
    {"file": "priest-ritual.jpg", "roles": ("priest",), "shots": ("ritual",), "events": ("wedding", "engagement", "upanayanam", "housewarming", "annaprasanam", "valaikappu")},
    {"file": "thaali-detail.jpg", "roles": (), "shots": ("detail",), "events": ("wedding", "engagement")},
    {"file": "mandap-decor.jpg", "roles": (), "shots": ("detail",), "events": ("wedding", "reception", "engagement")},
    {"file": "reception-stage.jpg", "roles": ("bride", "groom", "host"), "events": ("reception",)},
    {"file": "engagement-rings.jpg", "roles": ("bride", "groom"), "shots": ("detail", "ritual"), "events": ("engagement",)},
    {"file": "mother-maternity.jpg", "roles": ("expectant_mother",), "events": ("baby_shower", "maternity", "valaikappu")},
    {"file": "valaikappu-bangles.jpg", "roles": ("expectant_mother", "partner", "mother_of_expectant", "mother_in_law", "friend_of_mother", "grandmother", "aunt"), "events": ("valaikappu", "baby_shower")},
    {"file": "birthday-cake.jpg", "roles": ("birthday_person", "cake_helper"), "events": ("birthday",)},
    {"file": "birthday-friends.jpg", "roles": ("birthday_person", "best_friend"), "shots": ("candid",), "events": ("birthday",)},
    {"file": "birthday-person-portrait.jpg", "roles": ("birthday_person",), "shots": ("portrait",), "events": ("birthday",)},
    {"file": "birthday-portrait.jpg", "roles": ("birthday_person",), "events": ("birthday",)},
    {"file": "corporate-stage.jpg", "roles": ("ceo", "keynote_speaker", "emcee"), "events": ("corporate",)},
    {"file": "corporate-team.jpg", "roles": ("employee", "attendee", "team_lead", "department_head", "ceo", "retiree", "guest_of_honour"), "events": ("corporate", "retirement")},
    {"file": "retirement-honor.jpg", "roles": ("retiree", "spouse", "award_presenter"), "events": ("retirement",)},
    {"file": "upanayanam-boy.jpg", "roles": ("vatu",), "events": ("upanayanam",)},
    {"file": "upanayanam-family.jpg", "roles": ("vatu", "father", "mother"), "events": ("upanayanam",)},
    {"file": "upanayanam-priest-boy.jpg", "roles": ("vatu", "priest"), "shots": ("ritual",), "events": ("upanayanam",)},
    {"file": "upanayanam-relatives.jpg", "roles": ("relative", "uncle", "sibling"), "events": ("upanayanam",)},
    {"file": "housewarming-door.jpg", "roles": ("homeowner_a", "homeowner_b"), "events": ("housewarming",)},
    {"file": "anniversary-couple.jpg", "roles": ("spouse_a", "spouse_b"), "events": ("anniversary",)},
    {"file": "annaprasanam-rice.jpg", "roles": ("infant", "mother", "father"), "shots": ("ritual",), "events": ("annaprasanam",)},
    {"file": "parents-holding-baby.jpg", "roles": ("infant", "mother", "father"), "shots": ("portrait",), "events": ("annaprasanam",)},
    {"file": "grandparents-with-baby.jpg", "roles": ("maternal_grandparents", "paternal_grandparents", "infant"), "events": ("annaprasanam",)},
    {"file": "baby-portrait.jpg", "roles": ("infant",), "events": ("annaprasanam",)},
    {"file": "rice-bowl-detail.jpg", "roles": (), "shots": ("detail",), "events": ("annaprasanam", "housewarming", "valaikappu", "maternity", "wedding")},
    {"file": "groom-landscape-headroom.jpg", "roles": ("groom",), "events": ("wedding", "reception", "engagement")},
    {"file": "bride-landscape-headroom.jpg", "roles": ("bride",), "events": ("wedding", "reception", "engagement")},
    {"file": "couple-portrait-headroom.jpg", "roles": ("bride", "groom"), "events": ("wedding", "reception", "engagement")},
    {"file": "bride-parents-three.jpg", "roles": ("bride", "bride_mother", "bride_father", "groom"), "events": ("wedding", "reception", "engagement")},
    {"file": "emcee-one.jpg", "roles": ("emcee",), "events": ("corporate",)},
    {"file": "birthday-one-landscape.jpg", "roles": ("birthday_person",), "events": ("birthday",)},
    {"file": "upanayanam-three-landscape.jpg", "roles": ("vatu", "priest", "father"), "events": ("upanayanam",)},
    {"file": "baby-parents-landscape.jpg", "roles": ("infant", "mother", "father"), "events": ("annaprasanam",)},
)


def _score_photo(photo: dict, event: str, roles: set[str], shot: str) -> int:
    if event not in photo["events"]:
        return 0
    photo_roles = set(photo["roles"])
    shots = photo.get("shots")
    score = 1
    if shots and shot not in shots:
        score -= 2
    if not roles and not photo_roles and shot == "detail":
        return score + 6
    if not roles:
        return 0
    overlap = len(roles & photo_roles)
    if overlap == 0:
        return 0
    score += overlap * 3
    if photo_roles and photo_roles <= roles:
        score += 2
    if shots and shot in shots:
        score += 2
    return score


def _load_photo(spec: dict) -> dict | None:
    path = _find(spec["file"])
    if path is None:
        return None
    with Image.open(path) as handle:
        image = handle.convert("RGB")
    faces = detect_faces_pil(image)
    return {
        "id": spec["file"],
        "image": image,
        "faces": faces,
        "roles": set(spec["roles"]),
        "events": spec["events"],
    }


@lru_cache(maxsize=1)
def _pool() -> tuple:
    loaded = []
    for spec in PHOTO_POOL:
        photo = _load_photo(spec)
        if photo is not None:
            loaded.append(photo)
    return tuple(loaded)


def _cast_photo(file_name: str) -> dict | None:
    from app.template_library.cast import _pool as cast_pool

    for photo in cast_pool():
        if photo["id"] == file_name:
            return photo
    return None


@lru_cache(maxsize=24)
def _library_photo(file_name: str) -> dict | None:
    """A sample photograph from the album engine's registry, at its stored size (crops are in its pixels)."""
    from app.template_library.album_engine import SAMPLES

    path = SAMPLES / file_name
    if not path.exists():
        return None
    from app.placement import FaceBox
    from app.template_library.album_engine import home_events, registry
    from app.template_library.cast import _dhash

    row = next((item for item in registry() if item["file"] == file_name), {})
    with Image.open(path) as handle:
        image = handle.convert("RGB")
    faces = [FaceBox(h[0], h[1], h[2], h[3]) for h in row.get("heads") or []]
    return {
        "id": file_name,
        "image": image,
        "faces": faces,
        "hash": _dhash(image),
        "events": home_events(row),
        "roles": set(row.get("roles") or ()),
        "spec": None,
    }


def plan_spread(template: SpreadTemplate, *, used_album: set[str] | None = None) -> list[dict]:
    """The photograph stored on the slot, cropped so the subject sits inside the real mask."""
    used = set(used_album or ())
    hashes: list[int] = []
    placed: list[dict] = []
    for slot in template.slots:
        file_name = (slot.metadata or {}).get("preview_photo")
        shape = ((slot.metadata or {}).get("mask") or {}).get("shape") or "rect"
        if (slot.metadata or {}).get("needs_photo"):
            placed.append({"photo": None, "crop": None, "slot": slot, "shape": shape, "needs_photo": True})
            continue
        engine_crop = (slot.metadata or {}).get("preview_crop")
        if engine_crop and file_name:
            if file_name in used:
                raise RuntimeError(f"Repeated photograph {file_name} on {template.template_id}")
            from app.placement import Crop

            photo = _library_photo(file_name)
            if photo is None:
                raise RuntimeError(f"Missing library photograph {file_name} on {template.template_id}")
            used.add(file_name)
            x, y, w, h = (int(v) for v in engine_crop)
            placed.append({"photo": photo, "crop": Crop(x, y, w, h), "slot": slot, "shape": "rect"})
            continue
        photo = _cast_photo(file_name) if file_name else None
        if photo is None or photo["id"] in used:
            raise RuntimeError(
                f"Repeated or missing photograph for {template.event_key} "
                f"{template.look} {template.orientation} {template.sheet_size} #{template.index} "
                f"slot {slot.metadata.get('label')} file={file_name}"
            )
        if any(visually_same(photo["hash"], prev) for prev in hashes):
            raise RuntimeError(
                f"Visually duplicate photograph {photo['id']} on {template.event_key} "
                f"{template.sheet_size} #{template.index}"
            )
        holes = (slot.metadata or {}).get("cutouts") or []
        if (slot.metadata or {}).get("contain"):
            from app.placement import Crop

            crop = Crop(0, 0, photo["image"].width, photo["image"].height)
            used.add(photo["id"])
            hashes.append(photo["hash"])
            placed.append({"photo": photo, "crop": crop, "slot": slot, "shape": shape, "contain": True})
            continue
        crop = fit_in_mask(
            photo["image"].width,
            photo["image"].height,
            photo["faces"],
            slot.w,
            slot.h,
            shape,
            fold_ratio=(slot.metadata or {}).get("fold_ratio"),
            cutouts=[tuple(hole) for hole in holes] or None,
        )
        if crop is None:
            raise RuntimeError(
                f"Mask {shape} would cut a subject in {template.event_key} "
                f"{template.look} {template.orientation} {template.sheet_size} #{template.index} "
                f"slot {slot.metadata.get('label')} file={file_name}"
            )
        used.add(photo["id"])
        hashes.append(photo["hash"])
        placed.append({"photo": photo, "crop": crop, "slot": slot, "shape": shape})
    return placed


def _cover(image: Image.Image, width: int, height: int, shift: float) -> Image.Image:
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(1, int(image.width * scale)), max(1, int(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    center_x = (resized.width - width) * (0.5 + 0.35 * shift)
    center_y = (resized.height - height) * (0.5 - 0.25 * shift)
    left = min(max(0, int(center_x)), max(0, resized.width - width))
    top = min(max(0, int(center_y)), max(0, resized.height - height))
    return resized.crop((left, top, left + width, top + height))


_PAPER = {
    "wedding": (250, 246, 239),
    "reception": (248, 244, 238),
    "engagement": (249, 245, 240),
    "baby_shower": (247, 246, 242),
    "valaikappu": (250, 245, 238),
    "birthday": (249, 247, 242),
    "corporate": (244, 245, 246),
    "maternity": (248, 245, 242),
    "retirement": (245, 244, 241),
    "upanayanam": (250, 246, 236),
    "housewarming": (246, 247, 242),
    "anniversary": (250, 245, 240),
    "annaprasanam": (248, 246, 240),
}
_INK = (52, 42, 36)
_GOLD = (146, 122, 84)
_SERIF = "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf"


def _tracked(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font, fill, tracking: float) -> None:
    x, y = xy
    for character in text:
        draw.text((x, y), character, font=font, fill=fill)
        x += font.getlength(character) + tracking


def _engine_preview(template: SpreadTemplate, longest: int) -> bytes | None:
    """Album-engine pages render with their own paper, titles and windows."""
    if not template.slots or not all((slot.metadata or {}).get("preview_crop") for slot in template.slots):
        return None
    from app.template_library import album_engine
    from app.template_library.spread_render import render_page

    cell = album_engine.fill_cell(template.event_key, template.look, template.orientation, template.sheet_size)
    if template.index > len(cell.pages):
        return None
    page = cell.pages[template.index - 1]
    if page.review is not None or [p.file for p in page.placed] != [s.metadata["preview_photo"] for s in template.slots]:
        return None
    image = render_page(page, long_side=longest, label=False).convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=86, optimize=True)
    return buffer.getvalue()


def render_filled_preview(template: SpreadTemplate, *, longest: int = 1400) -> bytes:
    engine = _engine_preview(template, longest)
    if engine is not None:
        return engine
    scale = min(1.0, longest / max(template.width, template.height))
    width = max(1, int(template.width * scale))
    height = max(1, int(template.height * scale))
    paper = _PAPER.get(template.event_key, (248, 246, 242))
    if template.look == "candid":
        paper = tuple(min(255, channel + 3) for channel in paper)
    page = Image.new("RGB", (width, height), paper)

    for placed in plan_spread(template):
        slot = placed["slot"]
        if placed.get("needs_photo"):
            continue
        photo = placed["photo"]["image"]
        crop = placed["crop"]
        x = int(slot.x * scale)
        y = int(slot.y * scale)
        w = max(1, int(slot.w * scale))
        h = max(1, int(slot.h * scale))
        shape = placed.get("shape") or "rect"
        if placed.get("contain") or (slot.metadata or {}).get("contain"):
            inset = 0.92 if shape == "circle" else 0.90
            fit = min((slot.w * inset) / max(1, photo.width), (slot.h * inset) / max(1, photo.height))
            dw = max(1, int(photo.width * fit * scale))
            dh = max(1, int(photo.height * fit * scale))
            tile = photo.resize((dw, dh), Image.Resampling.LANCZOS)
            page.paste(tile, (x + (w - dw) // 2, y + (h - dh) // 2))
            continue
        tile = photo.crop((crop.x, crop.y, crop.x + crop.w, crop.y + crop.h)).resize(
            (w, h), Image.Resampling.LANCZOS
        ).convert("RGBA")
        holes = (slot.metadata or {}).get("cutouts") or []
        aspect = slot.w / max(1, slot.h)
        alpha = Image.new("L", (w, h), 0)
        mask_draw = ImageDraw.Draw(alpha)
        if shape == "rect":
            mask_draw.rectangle((0, 0, w - 1, h - 1), fill=255)
        else:
            polygon = [(point[0] * w, point[1] * h) for point in mask_path(shape, aspect=aspect)]
            mask_draw.polygon(polygon, fill=255)
        for hole in holes:
            hx, hy, hw, hh = hole
            mask_draw.rectangle(
                (int(hx * w), int(hy * h), int((hx + hw) * w), int((hy + hh) * h)),
                fill=0,
            )
        tile.putalpha(alpha)
        page.paste(tile, (x, y), tile)
    buffer = BytesIO()
    page.save(buffer, format="JPEG", quality=86, optimize=True)
    return buffer.getvalue()
