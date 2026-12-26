"""Place a real sample in a catalog slot only when the head, the shot, and the people match.

A photograph is used once in an album. A person file with no whole head is not in the pool.
The placed window keeps every face inside it, with eight percent of the window above the hair.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image

from app.subject_detect import detect_faces_pil
from app.template_library.head_gate import (
    MIN_PAGE_COVER,
    face_safe_crop,
    page_coverage,
    source_problems,
    top_pad,
    window_problems,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "fixtures" / "spread_library" / "generated_manifest.json"


@lru_cache(maxsize=1)
def _hard_files() -> frozenset[str]:
    if not MANIFEST.exists():
        return frozenset()
    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return frozenset(row["file"] for row in rows if row.get("hard"))


@lru_cache(maxsize=256)
def _open(path: str) -> Image.Image:
    return Image.open(path).convert("RGB")


@lru_cache(maxsize=1)
def load_photos() -> tuple[dict, ...]:
    from app.template_library.cast import SAMPLES, _find, _generated_samples

    hard = _hard_files()
    rows = []
    seen: set[str] = set()
    for spec in (*SAMPLES, *_generated_samples()):
        if spec.file in seen:
            continue
        path = _find(spec.file)
        if path is None:
            continue
        seen.add(spec.file)
        image = _open(str(path))
        faces = tuple(detect_faces_pil(image))
        problems = source_problems(image, faces, spec.category, spec.file in hard)
        if spec.file == "fit-friends-candid.jpg":
            problems = [*problems, "source_cuts_hair"]
        if problems:
            continue
        rows.append(
            {
                "file": spec.file,
                "path": path,
                "category": spec.category,
                "roles": tuple(spec.roles),
                "events": tuple(spec.events),
                "name": spec.file.lower(),
                "faces": faces,
            }
        )
    return tuple(rows)


def rejected_assets() -> list[dict]:
    from app.template_library.cast import SAMPLES, _find, _generated_samples

    hard = _hard_files()
    found = []
    seen: set[str] = set()
    for spec in (*SAMPLES, *_generated_samples()):
        if spec.file in seen:
            continue
        path = _find(spec.file)
        if path is None:
            continue
        seen.add(spec.file)
        image = _open(str(path))
        faces = detect_faces_pil(image)
        problems = source_problems(image, faces, spec.category, spec.file in hard)
        if problems:
            found.append({"file": spec.file, "problems": problems})
    return found


def _shot_matches(photo: dict, shot: str, tags: tuple[str, ...]) -> bool:
    category = photo["category"]
    name = photo["name"]
    if shot == "couple_portrait":
        return category == "couple"
    if shot == "group_photo":
        return category in {"group", "family"}
    if shot == "portrait":
        return category in {"bride", "groom", "mother", "honoree", "solo", "father"}
    if shot == "candid":
        return category in {"bride", "groom", "mother", "honoree", "solo", "couple", "group", "family"}
    if shot == "ritual_shot" or shot in {"thaali_tying", "ring_exchange", "ear_piercing", "nag_kattura", "sea_ship"}:
        return category in {"ritual", "couple", "bride", "groom", "family", "group"}
    if shot == "cake_cutting":
        return "cake" in name
    if shot == "kolam_vilakku":
        return any(tag in name for tag in tags) or any(word in name for word in ("vilakku", "kolam", "lamp"))
    if shot == "venue":
        return category == "building"
    if shot == "details_props":
        if tags:
            return any(tag in name for tag in tags)
        return category in {"detail", "ritual_item"}
    return False


def _roles_match(photo: dict, required: tuple[str, ...]) -> bool:
    if not required:
        return True
    have = set(photo["roles"])
    return all(role in have for role in required)


def _place(photo: dict, slot) -> dict | None:
    image = _open(str(photo["path"]))
    aspect = slot.w / max(1, slot.h)
    crop = face_safe_crop(image, photo["faces"], aspect)
    if window_problems(image, photo["faces"], crop):
        return None
    placed = dict(photo)
    placed["crop"] = crop
    placed["top_pad"] = top_pad(image, photo["faces"], crop)
    return placed


_PEOPLE_SHOTS = {"portrait", "couple_portrait", "group_photo", "candid", "ritual_shot", "thaali_tying", "ring_exchange"}
_PERSON_CATEGORIES = {"bride", "groom", "mother", "father", "honoree", "solo", "couple", "family", "group", "ritual"}


_WESTERN = ("tuxedo", "gen-wt-05-groom.jpg")


def _looks_of(photo: dict) -> set[str]:
    name = photo["name"]
    if any(token in name for token in _WESTERN):
        return {"candid"}
    if "gen-wc-" in name or "gen-bc-" in name:
        return {"candid"}
    if "gen-wt-" in name or "gen-bt-" in name:
        return {"traditional"}
    return {"traditional", "traditional_candid"}


def _chapter_matches(photo: dict, chapter: str, shot: str, tags: tuple[str, ...]) -> bool:
    """The photograph has to be the subject the chapter name asks for."""
    name = photo["name"]
    category = photo["category"]
    if chapter == "bride_arrival":
        return category == "bride"
    if chapter == "groom_arrival":
        return category == "groom"
    if chapter == "portraits":
        return category in {"bride", "groom"}
    if chapter == "candids":
        return "candid" in name
    if chapter == "blessings":
        return category in {"family", "group"} and "candid" not in name
    if chapter in {"muhurtham", "sendoff"}:
        return category == "couple"
    if chapter == "thaali":
        return "thaali" in name and photo["faces"] and category in {"couple", "ritual"}
    if chapter == "saptapadi":
        return "saptapadi" in name and category in {"couple", "ritual"} and photo["faces"]
    if chapter == "kanya_vara":
        return "kanya" in name or (category == "bride" and "ritual" in name)
    if chapter == "first_rituals":
        return "ritual" in name and "vilakku" not in name and "thaali" not in name
    if chapter == "vilakku":
        return "vilakku" in name or "lamp" in name
    if chapter == "venue":
        return "venue" in name or category == "building"
    if chapter == "mandap":
        return "mandap" in name
    if chapter == "welcome":
        return "thambalam" in name or "kumkum" in name
    if chapter == "metti":
        return "metti" in name
    if chapter == "kalasam":
        return "kalasam" in name or "coconut" in name
    if chapter in {"cake", "decor"}:
        return "cake" in name
    if chapter == "friends":
        return "friend" in name
    if chapter == "family":
        return "family" in name
    if chapter == "games":
        return "game" in name
    if chapter in {"arrival", "portrait", "close"}:
        return category in {"honoree", "solo"} or "portrait" in name or "arrival" in name
    return _shot_matches(photo, shot, tags) and _roles_match(photo, ())


def choose_photo(event: str, slot, index: int, used: set[str], look: str = "traditional", chapter: str = "") -> dict | None:
    pool = [
        photo
        for photo in load_photos()
        if (event in photo["events"] or not photo["events"]) and look in _looks_of(photo)
    ]
    matched = [
        photo
        for photo in pool
        if photo["file"] not in used and _chapter_matches(photo, chapter, slot.shot_type, slot.subject_tags)
    ]
    if not matched:
        return None
    start = (index - 1) % len(matched)
    ordered = matched[start:] + matched[:start]
    for photo in ordered:
        placed = _place(photo, slot)
        if placed is not None:
            return placed
    return None


def assign_spread(spread, used: set[str] | None = None) -> tuple[dict | None, ...]:
    """Fill one spread. A half-empty spread is left blank so a later spread can use the photograph."""
    own = used is None
    taken = set() if used is None else used
    chosen = []
    local: list[str] = []
    for slot in spread.slots:
        photo = choose_photo(spread.event, slot, spread.index + len(chosen), taken | set(local), spread.look, spread.chapter)
        if photo is not None:
            local.append(photo["file"])
        chosen.append(photo)
    left, right = page_coverage(spread, chosen)
    if left < MIN_PAGE_COVER or right < MIN_PAGE_COVER:
        return tuple(None for _ in spread.slots)
    if own:
        return tuple(chosen)
    taken.update(local)
    return tuple(chosen)


def assign_album(spreads) -> list[tuple]:
    used: set[str] = set()
    return [assign_spread(spread, used) for spread in spreads]
