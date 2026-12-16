"""Slot rules read from a PSD, then overridden in the admin UI.

The PSD remains the source of geometry. Who and what a slot must show starts
from the layer name or the AGIb block. Values saved from the UI replace those
fields and are what album fill uses.
"""
from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

from .role_pack_seed import packs_with_shared
from .slot_layer_info import build_info, edit_presets, parse_layer_info
from .slot_layer_info import roles_for_event as info_roles_for_event
from .treatment import known_tokens, parse_treatment, treatment_problems

SUBJECT_TAGS: tuple[str, ...] = (
    "vilakku",
    "kuthuvilakku",
    "nilavilakku",
    "flowers",
    "thaali",
    "rice_bowl",
    "kolam",
    "cake",
    "rings",
    "bangles",
    "mandap",
    "thambalam",
    "kumkum",
    "sandalwood",
    "coconut",
    "kalasam",
    "balloons",
    "plaque",
    "sacred_thread",
    "building",
    "stage",
    "conference_room",
    "metti",
)
COMPOUND_OPS = ("none", "union", "subtract")
REQUIREMENTS = ("required", "optional")
SHOT_TYPES = ("portrait", "candid", "ritual", "detail")
POSE_TYPES = ("full_body", "half_body", "close_up")
_TAG_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
_OVERRIDE_KEYS = (
    "roles",
    "optional_roles",
    "exclude",
    "requirement",
    "subject_tags",
    "compound_op",
    "shot_type",
    "pose_type",
    "min_faces",
    "max_faces",
    "crosses_fold",
    "treatment",
)


def _taxonomy_shot_types() -> list[str]:
    try:
        from .shot_taxonomy import shot_types

        names = list(shot_types())
    except Exception:
        names = []
    for name in SHOT_TYPES:
        if name not in names:
            names.append(name)
    return names


def roles_for_event(event: str) -> list[dict[str, str]]:
    slug = (event or "").strip().lower().replace(" ", "_").replace("-", "_")
    for pack in packs_with_shared():
        slugs = {item.replace("-", "_") for item in pack.get("event_type_slugs") or []}
        if slug in slugs or pack.get("slug") == slug:
            return [{"key": role["key"], "label": role["label"]} for role in pack["roles"]]
    return []


def vocabulary(event: str, extra_tags: list[str] | None = None) -> dict[str, Any]:
    tags = list(SUBJECT_TAGS)
    for tag in extra_tags or []:
        if tag not in tags:
            tags.append(tag)
    return {
        "roles": roles_for_event(event),
        "subject_tags": tags,
        "requirements": list(REQUIREMENTS),
        "compound_ops": list(COMPOUND_OPS),
        "shot_types": _taxonomy_shot_types(),
        "pose_types": list(POSE_TYPES),
        "treatments": known_tokens(),
    }


def _auto_source(brief: dict) -> str:
    source = brief.get("source") or "layer_name"
    if source == "layer_metadata":
        return "agib"
    if source == "shape_frame":
        return "shape"
    return "layer_name"


def _crosses(bbox: dict, width: int, height: int) -> bool:
    x, y = float(bbox.get("x") or 0), float(bbox.get("y") or 0)
    w, h = float(bbox.get("w") or 0), float(bbox.get("h") or 0)
    if width >= height:
        return x < width / 2 < x + w
    return y < height / 2 < y + h


def _auto_values(slot: dict, canvas: dict) -> dict[str, Any]:
    brief = slot.get("slot_brief") or {}
    bbox = slot.get("bbox") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    text = " ".join(str(brief.get(key) or "") for key in ("free_text",)).lower()
    instruction = str(slot.get("instruction_text") or "").lower()
    claimed_fold = "fold" in text or "fold" in instruction
    compound = None
    if slot.get("overlaps_with"):
        compound = "union"
    return {
        "roles": list(brief.get("must_include_roles") or []),
        "optional_roles": list(brief.get("optional_roles") or []),
        "exclude": list(brief.get("must_exclude_roles") or []),
        "requirement": brief.get("requirement"),
        "subject_tags": list(brief.get("required_objects") or []),
        "compound_op": compound or "none",
        "shot_type": brief.get("shot_type"),
        "pose_type": brief.get("pose_type"),
        "min_faces": brief.get("min_faces"),
        "max_faces": brief.get("max_faces"),
        "crosses_fold": bool(claimed_fold or (width and height and _crosses(bbox, width, height) and claimed_fold)),
        "treatment": parse_treatment(brief.get("treatment")),
        "geometry_crosses_fold": bool(width and height and _crosses(bbox, width, height)),
    }


def slot_view(slot: dict, canvas: dict, overrides: dict) -> dict[str, Any]:
    name = slot.get("slot_name") or ""
    brief = slot.get("slot_brief") or {}
    origin = _auto_source(brief)
    auto = _auto_values(slot, canvas)
    override = {key: overrides[key] for key in _OVERRIDE_KEYS if key in (overrides or {})}
    effective = dict(auto)
    sources = {}
    for key in _OVERRIDE_KEYS:
        if key in override:
            effective[key] = override[key]
            sources[key] = "ui"
        elif origin == "shape" and not auto.get(key):
            sources[key] = "empty"
        elif key == "crosses_fold":
            sources[key] = "geometry" if auto.get("geometry_crosses_fold") else origin
        elif key == "compound_op" and auto.get("compound_op") == "none":
            sources[key] = "empty"
        else:
            sources[key] = origin
    bbox = slot.get("bbox") or {}
    width = float(canvas.get("width") or 1)
    height = float(canvas.get("height") or 1)
    return {
        "slot_name": name,
        "bbox": {
            "x": bbox.get("x"),
            "y": bbox.get("y"),
            "w": bbox.get("w"),
            "h": bbox.get("h"),
        },
        "highlight": {
            "x_pct": round(float(bbox.get("x") or 0) / width * 100, 3),
            "y_pct": round(float(bbox.get("y") or 0) / height * 100, 3),
            "w_pct": round(float(bbox.get("w") or 0) / width * 100, 3),
            "h_pct": round(float(bbox.get("h") or 0) / height * 100, 3),
        },
        "read_from": origin,
        "auto": {key: auto.get(key) for key in _OVERRIDE_KEYS},
        "override": override,
        "effective": {key: effective.get(key) for key in _OVERRIDE_KEYS},
        "field_sources": sources,
    }


def file_slot_views(blueprint: dict, event: str | None = None) -> list[dict]:
    canvas = blueprint.get("canvas") or {}
    overrides = blueprint.get("slot_rule_overrides") or {}
    views = []
    for slot in blueprint.get("slots") or []:
        view = slot_view(slot, canvas, overrides.get(slot.get("slot_name") or "", {}))
        view["layer_info"] = layer_info_view(slot, blueprint, event)
        views.append(view)
    return views


def sentences_for(
    filename: str,
    views: list[dict],
    event: str,
    extra_tags: list[str],
    extra_treatments: list[str] | None = None,
) -> list[str]:
    known_roles = {role["key"] for role in roles_for_event(event)}
    known_tags = set(SUBJECT_TAGS) | set(extra_tags)
    problems = []
    for view in views:
        name = view["slot_name"]
        rules = view["effective"]
        where = f"On {filename}, slot {name}"
        requirement = rules.get("requirement")
        if requirement not in (None, *REQUIREMENTS):
            problems.append(f"{where} has requirement '{requirement}'. Use Required or Optional.")
        if requirement == "required" and not rules.get("roles") and not rules.get("subject_tags"):
            problems.append(f"{where} is required but does not say which people or subjects it must show.")
        for role in list(rules.get("roles") or []) + list(rules.get("optional_roles") or []) + list(rules.get("exclude") or []):
            if known_roles and role not in known_roles:
                problems.append(f"{where} asks for the role '{role}', which is not in this event's face registry.")
        for tag in rules.get("subject_tags") or []:
            if tag not in known_tags:
                problems.append(
                    f"{where} asks for the subject '{tag}', which is not in the tag vocabulary. Add it as an extra tag or pick an existing one."
                )
        op = rules.get("compound_op") or "none"
        if op not in COMPOUND_OPS:
            problems.append(f"{where} has compound op '{op}'. Use none, union, or subtract.")
        shot = rules.get("shot_type")
        known_shots = set(_taxonomy_shot_types())
        if shot not in (None, *known_shots):
            problems.append(f"{where} has shot type '{shot}'. Pick a shot type from this event's list.")
        if rules.get("shot_type") == "detail" and not rules.get("subject_tags"):
            problems.append(f"{where} is a detail shot but has no subject tag, so a whole object cannot be checked.")
        if rules.get("crosses_fold") and not view["auto"].get("geometry_crosses_fold"):
            problems.append(f"{where} is marked as crossing the fold, but the frame stays on one side of the page.")
        for sentence in treatment_problems(list(rules.get("treatment") or []), extra_treatments):
            problems.append(f"{where}: {sentence}")
    return problems


def clean_override(raw: dict) -> dict:
    out = {}
    for key in _OVERRIDE_KEYS:
        if key not in raw or raw[key] is None:
            continue
        value = raw[key]
        if key == "treatment":
            out[key] = parse_treatment(value)
        elif key in {"roles", "exclude", "subject_tags", "optional_roles"}:
            if isinstance(value, str):
                value = [part.strip() for part in re.split(r"[,+|]", value) if part.strip()]
            out[key] = [str(item).strip().lower().replace(" ", "_").replace("-", "_") for item in value]
        elif key in {"min_faces", "max_faces"}:
            out[key] = int(value)
        elif key == "crosses_fold":
            out[key] = bool(value) if not isinstance(value, str) else value.strip().lower() in {"1", "true", "yes"}
        else:
            out[key] = str(value).strip().lower()
    return out


def apply_overrides(blueprint: dict, updates: list[dict]) -> tuple[dict, list[str]]:
    stored = dict(blueprint.get("slot_rule_overrides") or {})
    known = {slot.get("slot_name") for slot in blueprint.get("slots") or []}
    missing = []
    for item in updates:
        name = item.get("slot_name")
        if name not in known:
            missing.append(str(name))
            continue
        current = dict(stored.get(name) or {})
        current.update(clean_override(item))
        stored[name] = current
    blueprint = dict(blueprint)
    blueprint["slot_rule_overrides"] = stored
    return blueprint, missing


def effective_brief(slot: dict, blueprint: dict) -> dict:
    canvas = blueprint.get("canvas") or {}
    overrides = (blueprint.get("slot_rule_overrides") or {}).get(slot.get("slot_name") or "", {})
    view = slot_view(slot, canvas, overrides)
    rules = view["effective"]
    brief = dict(slot.get("slot_brief") or {})
    brief.update(
        {
            "must_include_roles": rules.get("roles") or [],
            "optional_roles": rules.get("optional_roles") or [],
            "must_exclude_roles": rules.get("exclude") or [],
            "requirement": rules.get("requirement"),
            "required_objects": rules.get("subject_tags") or [],
            "shot_type": rules.get("shot_type"),
            "pose_type": rules.get("pose_type"),
            "min_faces": rules.get("min_faces"),
            "max_faces": rules.get("max_faces"),
            "compound_op": rules.get("compound_op"),
            "crosses_fold": rules.get("crosses_fold"),
            "treatment": rules.get("treatment") or [],
        }
    )
    return brief


def rules_to_csv(files: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["file_id", "filename", "slot_name", *_OVERRIDE_KEYS],
    )
    writer.writeheader()
    for file in files:
        for slot in file["slots"]:
            row = {"file_id": file["file_id"], "filename": file["filename"], "slot_name": slot["slot_name"]}
            row.update({key: _csv_cell(slot["effective"].get(key)) for key in _OVERRIDE_KEYS})
            writer.writerow(row)
    return buffer.getvalue()


def _csv_cell(value: Any) -> str:
    if isinstance(value, list):
        return "+".join(str(item) for item in value)
    if value is None:
        return ""
    return str(value)


def parse_rules_import(payload: bytes, content_type: str) -> tuple[list[dict], list[str]]:
    text = payload.decode("utf-8-sig")
    extra: list[str] = []
    if "json" in content_type or text.lstrip().startswith("{") or text.lstrip().startswith("["):
        data = json.loads(text)
        if isinstance(data, dict):
            extra = [str(tag) for tag in data.get("extra_subject_tags") or []]
            rows = data.get("slots") or []
        else:
            rows = data
        return rows, extra
    reader = csv.DictReader(io.StringIO(text))
    return list(reader), extra


def normalize_extra_tag(tag: str) -> str | None:
    cleaned = tag.strip().lower().replace(" ", "_").replace("-", "_")
    if _TAG_RE.match(cleaned):
        return cleaned
    return None


# ---- Slot layer info: placing / rule / edit from the PSD layer name ----

def psd_layer_info(slot: dict, event: str | None = None) -> dict:
    """Info parsed at upload; older blueprints fall back to parsing the raw layer name."""
    stored = slot.get("layer_info")
    if isinstance(stored, dict) and stored.get("has_info"):
        return stored
    raw = (slot.get("slot_brief") or {}).get("raw_layer_name") or slot.get("raw_layer_name")
    if raw:
        return parse_layer_info(raw, event=event)
    return parse_layer_info(None)


def layer_info_view(slot: dict, blueprint: dict, event: str | None = None, album_override: dict | None = None) -> dict:
    """PSD value, template (admin) edit, album (user) edit, and the effective one."""
    psd = psd_layer_info(slot, event)
    admin = (blueprint.get("slot_layer_info_overrides") or {}).get(slot.get("slot_name") or "")
    effective, source = psd, ("psd" if psd.get("has_info") else "none")
    if admin:
        effective, source = admin, ("manifest" if admin.get("origin") == "golden_manifest" else "template")
    if album_override:
        effective, source = album_override, "album"
    return {"psd": psd, "template_override": admin, "album_override": album_override, "effective": effective, "source": source}


def validate_layer_info(fields: dict, *, base_name: str = "", event: str | None = None) -> dict:
    values = {key: fields.get(key) for key in ("placing", "rule", "edit")}
    return build_info(values, base_name=base_name, event=event)


def layer_info_vocabulary(event: str | None) -> dict:
    return {
        "roles": [{"key": key, "label": label} for key, label in info_roles_for_event(event).items()],
        "edits": edit_presets(),
        "format": "placing: <shot + framing> | rule: <roles>(<count>) | edit: <edit>",
    }
