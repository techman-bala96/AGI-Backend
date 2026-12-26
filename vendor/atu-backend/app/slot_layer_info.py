"""Slot layer info: who goes in a photo slot, how it is framed, and how it is edited.

A photographer types the info into the slot layer name in Photoshop, after the
original name and a double bar:

    Rectangle 1 || placing: friends group (wide) | rule: frd(4-6) | edit: natural

A name may also be only the info ("placing: ... | rule: ... | edit: ...").
Names without info stay ordinary slots. Parsing is rule based (no model calls).

Rule grammar
    rule    := "none" | term ("+" term)* [ "(" count ")" ]
    term    := role [ ":" relation ] | "obj:" label
    count   := N | N "-" M | N "+"
Roles: bride, groom, bday (birthday person), frd, fam, nbr, col, priest.
Friendly words are accepted (friends -> frd, family -> fam, neighbour -> nbr,
colleague -> col, birthday person -> bday). Event categories narrow the main
roles; extra_roles extends the list.

Edit presets: natural, warm tone, b&w (extra_edits extends the list).

This module is kept identical in the template service and the album API.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

INFO_KEYS = ("placing", "rule", "edit")

SUPPORT_ROLES: dict[str, str] = {
    "frd": "Friend",
    "fam": "Family",
    "nbr": "Neighbour",
    "col": "Colleague",
    "priest": "Priest",
}
MAIN_ROLES: dict[str, str] = {
    "bride": "Bride",
    "groom": "Groom",
    "bday": "Birthday person",
}
# Main people per event category. Unknown categories accept every main role.
EVENT_MAIN_ROLES: dict[str, tuple[str, ...]] = {
    "wedding": ("bride", "groom"),
    "muhurtham": ("bride", "groom"),
    "reception": ("bride", "groom"),
    "engagement": ("bride", "groom"),
    "nichayathartham": ("bride", "groom"),
    "birthday": ("bday",),
    "kids_birthday": ("bday",),
}
ROLE_ALIASES: dict[str, str] = {
    "friend": "frd",
    "friends": "frd",
    "frds": "frd",
    "family": "fam",
    "families": "fam",
    "neighbour": "nbr",
    "neighbours": "nbr",
    "neighbor": "nbr",
    "neighbors": "nbr",
    "colleague": "col",
    "colleagues": "col",
    "coworker": "col",
    "coworkers": "col",
    "birthday person": "bday",
    "birthday_person": "bday",
    "birthday-person": "bday",
    "birthday": "bday",
    "priests": "priest",
    "object": "obj",
    "place": "obj",
}
EDIT_PRESETS: dict[str, str] = {
    "natural": "natural",
    "warm tone": "warm tone",
    "b&w": "b&w",
}
EDIT_ALIASES: dict[str, str] = {
    "warm": "warm tone",
    "warmtone": "warm tone",
    "warm-tone": "warm tone",
    "warm_tone": "warm tone",
    "bw": "b&w",
    "b/w": "b&w",
    "b & w": "b&w",
    "black and white": "b&w",
    "black & white": "b&w",
    "black&white": "b&w",
    "mono": "b&w",
    "none": "natural",
}

_SPLIT_RE = re.compile(r"\|\|")
_KEY_AT_START_RE = re.compile(r"^\s*(placing|rule|edit)\s*:", re.IGNORECASE)
_SINGLE_BAR_KEY_RE = re.compile(r"\|\s*(placing|rule|edit)\s*:", re.IGNORECASE)
_SEGMENT_RE = re.compile(r"^\s*([A-Za-z_ ]+?)\s*:\s*(.*?)\s*$", re.DOTALL)
_COUNT_RE = re.compile(r"\(\s*([^()]*)\s*\)\s*$")
_COUNT_VALUE_RE = re.compile(r"^(\d+)\s*(?:(-|–|—|to)\s*(\d+)|(\+))?$", re.IGNORECASE)
_SPACES_RE = re.compile(r"\s+")
_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9 &'._/-]{0,60}$")


def _clean(text: str | None) -> str:
    return _SPACES_RE.sub(" ", str(text or "")).strip()


def roles_for_event(event: str | None = None, extra_roles: Iterable[str] | None = None) -> dict[str, str]:
    """Role tokens allowed for an event category, token -> label."""
    slug = _clean(event).lower().replace(" ", "_").replace("-", "_")
    mains = EVENT_MAIN_ROLES.get(slug, tuple(MAIN_ROLES))
    out = {key: MAIN_ROLES[key] for key in mains}
    out.update(SUPPORT_ROLES)
    for extra in extra_roles or []:
        token = _clean(extra).lower()
        if token and token not in out:
            out[token] = token
    return out


def edit_presets(extra_edits: Iterable[str] | None = None) -> list[str]:
    names = list(EDIT_PRESETS)
    for extra in extra_edits or []:
        token = _clean(extra).lower()
        if token and token not in names:
            names.append(token)
    return names


def split_layer_name(name: str | None) -> tuple[str, str | None]:
    """Return (original name, info text or None)."""
    text = str(name or "").strip()
    if not text:
        return "", None
    parts = _SPLIT_RE.split(text, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    if _KEY_AT_START_RE.match(text):
        return "", text
    match = _SINGLE_BAR_KEY_RE.search(text)
    if match:
        return text[: match.start()].strip(), text[match.start() + 1 :].strip()
    return text, None


def _error(field: str, message: str) -> dict[str, str]:
    return {"field": field, "message": message}


def parse_count(text: str) -> tuple[dict[str, int | None] | None, str | None]:
    value = _clean(text)
    match = _COUNT_VALUE_RE.match(value)
    if not match:
        return None, f"Count '{value}' is not a number or range. Write (2), (4-6) or (3+)."
    low = int(match.group(1))
    if match.group(4):
        high = None
    elif match.group(3):
        high = int(match.group(3))
    else:
        high = low
    if low < 1:
        return None, "Count must be at least 1."
    if high is not None and high < low:
        return None, f"Count range {low}-{high} goes backwards."
    return {"min": low, "max": high}, None


def parse_rule(
    text: str | None,
    *,
    event: str | None = None,
    extra_roles: Iterable[str] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    raw = _clean(text)
    if not raw:
        return None, [_error("rule", "Rule is empty. Write roles like bride+groom(2), or none.")]
    errors: list[dict[str, str]] = []
    lowered = raw.lower()
    if lowered == "none":
        return {"text": "none", "none": True, "people": [], "objects": [], "count": None}, []
    if re.match(r"^none\b", lowered):
        return None, [_error("rule", "A none rule cannot have roles or a count.")]

    body = raw
    count = None
    count_match = _COUNT_RE.search(body)
    if count_match:
        count, problem = parse_count(count_match.group(1))
        if problem:
            errors.append(_error("rule", problem))
        body = body[: count_match.start()].strip()
    if "(" in body or ")" in body:
        errors.append(_error("rule", "The count must be at the end in brackets, like bride+groom(2)."))
        body = body.replace("(", " ").replace(")", " ")

    allowed = roles_for_event(event, extra_roles)
    people: list[dict[str, str | None]] = []
    objects: list[str] = []
    seen: set[tuple[str, str | None]] = set()
    terms = [term.strip() for term in body.split("+")]
    if not body.strip() or any(not term for term in terms):
        errors.append(_error("rule", "Rule has an empty role. Join roles with + like groom+frd."))
        terms = [term for term in terms if term]
    for term in terms:
        role_text, _, relation_text = term.partition(":")
        role = _clean(role_text).lower()
        role = ROLE_ALIASES.get(role, role)
        relation = _clean(relation_text).lower() or None
        if role == "none":
            errors.append(_error("rule", "none cannot be joined with other roles."))
            continue
        if role == "obj":
            if not relation:
                errors.append(_error("rule", "obj needs a label, like obj:marriage building."))
                continue
            if not _LABEL_RE.match(relation):
                errors.append(_error("rule", f"Object label '{relation}' has characters that are not allowed."))
                continue
            if relation in objects:
                errors.append(_error("rule", f"obj:{relation} is written twice."))
                continue
            objects.append(relation)
            continue
        if role not in allowed:
            known = ", ".join(sorted(allowed))
            errors.append(_error("rule", f"Unknown role '{role}'. Use one of: {known}, obj:<label>, none."))
            continue
        if relation is not None and not _LABEL_RE.match(relation):
            errors.append(_error("rule", f"Relation '{relation}' has characters that are not allowed."))
            continue
        key = (role, relation)
        if key in seen:
            label = role + (f":{relation}" if relation else "")
            errors.append(_error("rule", f"{label} is written twice."))
            continue
        seen.add(key)
        people.append({"role": role, "relation": relation})

    if count is not None and not errors:
        if not people:
            errors.append(_error("rule", "A count needs at least one person role."))
        elif count["max"] is not None and count["max"] < len(people):
            errors.append(
                _error("rule", f"Count allows at most {count['max']} people but the rule names {len(people)} roles.")
            )
    if errors:
        return None, errors
    rule = {
        "text": format_rule(people, objects, count),
        "none": False,
        "people": people,
        "objects": objects,
        "count": count,
    }
    return rule, []


def format_rule(people: list[dict[str, Any]], objects: list[str], count: dict[str, Any] | None) -> str:
    terms = [p["role"] + (f":{p['relation']}" if p.get("relation") else "") for p in people]
    terms += [f"obj:{label}" for label in objects]
    text = "+".join(terms) or "none"
    if count:
        low, high = count.get("min"), count.get("max")
        if high is None:
            text += f"({low}+)"
        elif high == low:
            text += f"({low})"
        else:
            text += f"({low}-{high})"
    return text


def parse_edit(text: str | None, *, extra_edits: Iterable[str] | None = None) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    raw = _clean(text).lower()
    choices = ", ".join(edit_presets(extra_edits))
    if not raw:
        return None, [_error("edit", f"Edit is empty. Use one of: {choices}.")]
    preset = EDIT_ALIASES.get(raw, raw)
    if preset not in edit_presets(extra_edits):
        return None, [_error("edit", f"Unknown edit '{raw}'. Use one of: {choices}.")]
    return {"text": preset, "preset": preset}, []


def parse_placing(text: str | None) -> tuple[str | None, list[dict[str, str]]]:
    value = _clean(text)
    if not value:
        return None, [_error("placing", "Placing is empty. Describe the shot, like couple (wide).")]
    if len(value) > 120:
        return None, [_error("placing", "Placing is longer than 120 characters.")]
    if "|" in value:
        return None, [_error("placing", "Placing cannot contain |.")]
    return value, []


def empty_info(base_name: str = "") -> dict[str, Any]:
    return {
        "has_info": False,
        "base_name": base_name,
        "info_text": None,
        "placing": None,
        "rule": None,
        "edit": None,
        "canonical": None,
        "fields": {key: None for key in INFO_KEYS},
        "errors": [],
        "valid": True,
    }


def build_info(
    fields: dict[str, str | None],
    *,
    base_name: str = "",
    info_text: str | None = None,
    event: str | None = None,
    extra_roles: Iterable[str] | None = None,
    extra_edits: Iterable[str] | None = None,
    errors: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Validate placing/rule/edit text values. Keys that are absent stay empty."""
    out = empty_info(base_name)
    out["has_info"] = True
    out["info_text"] = info_text
    out["fields"] = {key: (None if fields.get(key) is None else _clean(fields.get(key))) for key in INFO_KEYS}
    problems = list(errors or [])
    if fields.get("placing") is not None:
        out["placing"], found = parse_placing(fields.get("placing"))
        problems += found
    if fields.get("rule") is not None:
        out["rule"], found = parse_rule(fields.get("rule"), event=event, extra_roles=extra_roles)
        problems += found
    if fields.get("edit") is not None:
        out["edit"], found = parse_edit(fields.get("edit"), extra_edits=extra_edits)
        problems += found
    out["errors"] = problems
    out["valid"] = not problems
    if out["valid"]:
        out["canonical"] = format_info(
            out["placing"],
            out["rule"]["text"] if out["rule"] else None,
            out["edit"]["text"] if out["edit"] else None,
        )
    return out


def parse_layer_info(
    name: str | None,
    *,
    event: str | None = None,
    extra_roles: Iterable[str] | None = None,
    extra_edits: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Parse a slot layer name. Names without info come back valid with has_info False."""
    base, info_text = split_layer_name(name)
    if info_text is None:
        return empty_info(base)
    fields: dict[str, str | None] = {}
    errors: list[dict[str, str]] = []
    if not info_text.strip():
        errors.append(_error("info", "Nothing after ||. Write placing: ... | rule: ... | edit: ..."))
    for segment in info_text.split("|"):
        if not segment.strip():
            continue
        match = _SEGMENT_RE.match(segment)
        if not match:
            errors.append(_error("info", f"'{_clean(segment)}' has no key. Start it with placing:, rule: or edit:."))
            continue
        key = _clean(match.group(1)).lower()
        if key not in INFO_KEYS:
            errors.append(_error("info", f"Unknown key '{key}'. Use placing, rule or edit."))
            continue
        if key in fields:
            errors.append(_error(key, f"{key} is written twice."))
            continue
        fields[key] = match.group(2)
    return build_info(
        fields,
        base_name=base,
        info_text=info_text,
        event=event,
        extra_roles=extra_roles,
        extra_edits=extra_edits,
        errors=errors,
    )


def format_info(placing: str | None, rule: str | None, edit: str | None) -> str:
    parts = []
    if placing:
        parts.append(f"placing: {placing}")
    if rule:
        parts.append(f"rule: {rule}")
    if edit:
        parts.append(f"edit: {edit}")
    return " | ".join(parts)


def format_layer_name(base_name: str, info: str) -> str:
    """Name to write back into a PSD slot layer."""
    base = _clean(base_name)
    return f"{base} || {info}" if base else info
