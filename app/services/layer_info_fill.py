"""Use a slot's layer info (placing | rule | edit) when choosing and editing its photo.

Rule based, no model calls. Flow: the slot's rule says who must be in the photo and
how many faces; placing says what kind of shot it is (its series, e.g. thaali,
saptapadi, couple, venue); edit says which preset to apply after the photo is placed.

- Main roles (bride, groom, birthday person) and role:relation terms resolve to the
  people the customer registered. Roles nobody registered are listed as unchecked.
- Generic support roles (frd, fam, nbr, col, priest) only count toward the face count.
- Series: a slot prefers photos of its own series, so photos of one series sit in
  neighbouring slots when those slots share a placing.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Iterable

from .fill_assign import SlotIn

MAIN_RULE_ROLES = {"bride": ("bride",), "groom": ("groom",), "bday": ("birthday_person", "bday")}
SUPPORT_ROLE_KEYS = {
    "frd": ("friend", "friends", "frd"),
    "fam": ("family", "fam"),
    "nbr": ("neighbour", "neighbor", "nbr"),
    "col": ("colleague", "col"),
    "priest": ("priest",),
}

# Series words, checked in this order. The first series with a matching word wins.
# "with fire" / "at fire" means the saptapadi walk around the fire; a bare "fire ritual"
# (homam with the priest) is the general ritual series.
SERIES_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("thaali", ("thaali", "thali", "mangalsutra")),
    ("saptapadi", ("saptapadi", "seven steps", "with fire", "at fire", "around fire")),
    ("kanya", ("kanya", "kanyadaan")),
    ("ritual", ("ritual", "homam", "priest", "fire")),
    ("mandap", ("mandap", "decor", "stage")),
    ("venue", ("venue", "building", "hall", "entrance")),
    ("family", ("family",)),
    ("friends", ("friends", "friend", "candid", "candids")),
    ("couple", ("couple",)),
    ("groom", ("groom",)),
    ("bride", ("bride",)),
)
PLACE_SERIES = {"venue", "mandap"}

# Framing words in placing -> band of (largest face height / photo height).
FRAMING_BANDS: tuple[tuple[str, tuple[float, float]], ...] = (
    ("walking", (0.0, 0.125)),
    ("full body", (0.0, 0.15)),
    ("upper body", (0.15, 0.30)),
    ("close-up", (0.28, 1.0)),
    ("close up", (0.28, 1.0)),
    ("close", (0.22, 1.0)),
    ("full frame", (0.11, 0.21)),
    ("wide", (0.08, 0.21)),
)


def framing_of(placing: str | None) -> tuple[float, float] | None:
    text = str(placing or "").lower()
    for word, band in FRAMING_BANDS:
        if word in text:
            return band
    return None

EDIT_TOKENS = {"natural": [], "warm tone": ["warm"], "b&w": ["black_and_white"]}
# Same presets as slot.edit_params for the page renderers (export.py, studio_jobs.py).
EDIT_PARAMS = {"warm tone": {"temperature": 30}, "b&w": {"saturation": 0.0, "vibrance": -100}}

_WORD_RE = re.compile(r"[a-z]+")
_STOP = {"gen", "wt", "wc", "jpg", "jpeg", "png", "wedding", "fullhead", "the", "with", "and", "of"}


def series_of(text: str | None) -> str:
    blob = " " + re.sub(r"[_\-./]+", " ", str(text or "").lower()) + " "
    for series, words in SERIES_WORDS:
        for word in words:
            if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", blob):
                return series
    return ""


def words_of(text: str | None) -> set[str]:
    return {w for w in _WORD_RE.findall(str(text or "").lower()) if w not in _STOP and len(w) > 2}



def _rule_role(role_key: str) -> str:
    key = (role_key or "").lower().split(":")[0].strip()
    for rule, keys in MAIN_RULE_ROLES.items():
        if key in keys or key == rule:
            return rule
    for rule, keys in SUPPORT_ROLE_KEYS.items():
        if key in keys or key == rule:
            return rule
    if key in ("father", "mother", "brother", "sister", "grandfather", "grandmother", "uncle", "aunt", "cousin", "son", "daughter", "relative", "parent", "parents"):
        return "fam"
    return key


def photo_series(roles: Iterable[str], places: list[str], labels: list[str], face_count: int) -> str:
    """Series of a photo from what the app knows about it, never from the file name:
    objects / places the user registered and tagged, labels from image analysis, then the
    registered people in it (bride + groom -> couple, family members -> family, ...)."""
    rules = {_rule_role(r) for r in roles if r}
    for text in list(places) + list(labels):
        series = series_of(text)
        if series:
            # Disambiguate fire ceremonies: groom without bride in a 2-person fire shot
            # is the homam/priest ritual; bride+groom or 3+ people at fire is saptapadi.
            if series == "ritual" and face_count >= 3:
                return "saptapadi"
            if series == "ritual" and "bride" in rules and "groom" in rules:
                return "saptapadi"
            return series
    if "bride" in rules and "groom" in rules:
        return "couple" if face_count <= 3 else ("family" if "fam" in rules else "friends" if "frd" in rules else "couple")
    if "fam" in rules and face_count >= 3:
        return "family"
    if "frd" in rules and face_count >= 3:
        return "friends"
    if rules == {"groom"} or (rules and rules <= {"groom"} and face_count <= 2):
        return "groom"
    if rules == {"bride"} or (rules and rules <= {"bride"} and face_count <= 2):
        return "bride"
    return ""

def photo_kind_for(series: str, face_count: int) -> str:
    """Shot type of a photo: a place/decor series is a detail shot even with small people in it."""
    if series in PLACE_SERIES:
        return "detail"
    return "group" if face_count >= 3 else "couple" if face_count == 2 else "portrait" if face_count else "detail"


def effective_info(instructions: dict | None) -> dict | None:
    ins = instructions or {}
    info = ins.get("layer_info_override") or ins.get("layer_info")
    if isinstance(info, dict) and info.get("has_info") and info.get("valid", True):
        return info
    return None


def edit_ops(preset: str | None) -> list[dict]:
    from .treatment import treatment_to_ops

    tokens = EDIT_TOKENS.get(str(preset or "natural").strip().lower(), [])
    ops, _problems = treatment_to_ops(tokens) if tokens else ([], [])
    return ops


def _idents_for(role: str, relation: str | None, by_role: dict[str, list]) -> list:
    keys: list[str] = []
    if relation:
        keys += [relation, relation.replace(" ", "_"), f"{role}_{relation}".replace(" ", "_")]
    keys += list(MAIN_RULE_ROLES.get(role, ())) if not relation else []
    found = []
    for key in keys:
        for ident in by_role.get(key, []):
            if ident not in found:
                found.append(ident)
    return found


def apply_layer_info(slot: SlotIn, info: dict | None, by_role: dict[str, list] | None = None) -> SlotIn:
    """Return the slot with rule, placing and edit applied. Unchanged when there is no info."""
    if not info:
        return slot
    by_role = by_role or {}
    rule = info.get("rule") or {}
    placing = str(info.get("placing") or "")
    edit = (info.get("edit") or {}).get("preset") or "natural"
    people = list(rule.get("people") or [])
    required: set[str] = set()
    roles: set[str] = set()
    unchecked: list[str] = []
    for term in people:
        role = str(term.get("role") or "")
        relation = term.get("relation")
        roles.add(role if not relation else f"{role}:{relation}")
        if role in MAIN_RULE_ROLES or relation:
            idents = _idents_for(role, relation, by_role)
            if idents:
                required |= {str(i.id) for i in idents}
            else:
                unchecked.append(role + (f":{relation}" if relation else ""))
    count = rule.get("count") or None
    if rule.get("none"):
        min_c, max_c = 0, 99
    elif count:
        min_c = int(count.get("min") or 0)
        max_c = int(count["max"]) if count.get("max") is not None else 99
    else:
        min_c = max_c = len(people) if people else 0
        if not people:
            max_c = 99
    series = series_of(placing)
    if rule.get("none") or series in PLACE_SERIES:
        shot = "detail"
    elif max_c == 1:
        shot = "portrait"
    elif max_c == 2:
        shot = "couple"
    else:
        shot = "group"
    return replace(
        slot,
        required=required or set(slot.required),
        roles=roles or set(slot.roles),
        min_count=min_c,
        max_count=max_c,
        shot_type=shot,
        content="place" if shot == "detail" else "people",
        series=series,
        placing=placing,
        placing_words=words_of(placing),
        edit=edit,
        framing=framing_of(placing),
        unchecked_roles=unchecked,
        allow_uncovered=True,
    )
