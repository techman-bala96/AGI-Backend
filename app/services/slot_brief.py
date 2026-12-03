"""
ATU → AGI slot briefing helpers (atu-slot-brief-v1).

Maps BlueprintSlot.instruction_text + slot_brief into Slot.instructions and
SlotRule seed fields. Also parses legacy instruction_text / layer names when
slot_brief is absent.
"""
from __future__ import annotations

import re
from typing import Any


def _slug(value: str | None) -> str:
    s = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return re.sub(r"[^a-z0-9_]+", "", s)


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[+,;|/]+", value)
        return [_slug(p) for p in parts if p and str(p).strip()]
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for item in value:
            s = _slug(str(item))
            if s:
                out.append(s)
        return out
    return []


def normalize_slot_brief(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize ATU slot_brief dict to a stable AGI shape."""
    raw = raw or {}
    min_faces = raw.get("min_faces")
    max_faces = raw.get("max_faces")
    try:
        min_faces = int(min_faces) if min_faces is not None else None
    except (TypeError, ValueError):
        min_faces = None
    try:
        max_faces = int(max_faces) if max_faces is not None else None
    except (TypeError, ValueError):
        max_faces = None
    pose = raw.get("pose_type")
    pose = _slug(str(pose)) if pose else None
    return {
        "scene_type": _slug(str(raw["scene_type"])) if raw.get("scene_type") else None,
        "chapter": _slug(str(raw["chapter"])) if raw.get("chapter") else None,
        "must_include_roles": _as_list(raw.get("must_include_roles")),
        "must_exclude_roles": _as_list(raw.get("must_exclude_roles")),
        "min_faces": min_faces,
        "max_faces": max_faces,
        "pose_type": pose or None,
        "required_objects": _as_list(raw.get("required_objects")),
        "free_text": (str(raw["free_text"]).strip() if raw.get("free_text") else None),
        "raw_layer_name": raw.get("raw_layer_name"),
        "source": raw.get("source") or "atu",
        "requirement": (str(raw["requirement"]).strip().lower() if raw.get("requirement") else None),
        "shot_type": (str(raw["shot_type"]).strip().lower() if raw.get("shot_type") else None),
        "content_type": (str(raw["content_type"]).strip().lower() if raw.get("content_type") else None),
        "compound_group": (str(raw["compound_group"]).strip() if raw.get("compound_group") else None),
        "compound_fill": (str(raw["compound_fill"]).strip().lower() if raw.get("compound_fill") else None),
        "compound_op": (str(raw["compound_op"]).strip().lower() if raw.get("compound_op") else None),
    }


_SCENE_KW = {
    "entrance": ["entrance", "entry", "front gate", "welcome arch", "front entrance"],
    "stage": ["stage", "dias", "dais", "mandap", "stage portrait"],
    "cake": ["cake", "cake cut", "cake cutting"],
    "thaali": ["thaali", "thali", "mangalsutra", "thirumangalyam"],
    "nalangu": ["nalangu"],
    "oonjal": ["oonjal", "swing"],
    "family_group": ["family group", "group family", "family photo", "group photo"],
    "couple": ["couple portrait", "couple photo", "bride and groom"],
    "ring": ["ring exchange", "ring ceremony"],
    "blessing": ["blessing", "akshatai"],
    "guest_line": ["guest line", "receiving line", "guest greeting"],
    "getting_ready": ["getting ready", "makeup", "bridal prep"],
}


def infer_brief_from_text(text: str | None, slot_name: str | None = None) -> dict[str, Any]:
    """Fallback brief when ATU only sends instruction_text / layer name."""
    brief = normalize_slot_brief({})
    blob = " ".join(x for x in [(text or ""), (slot_name or "")] if x).lower()
    if not blob.strip():
        return brief
    brief["free_text"] = (text or "").strip() or None
    if slot_name and slot_name.lower().startswith("slot-"):
        head = slot_name[5:].split("__")[0].split("|")[0]
        parts = head.split("-", 1)
        if parts:
            brief["chapter"] = _slug(parts[0]) or None
        if len(parts) > 1:
            brief["scene_type"] = _slug(parts[1]) or None
    for scene, kws in _SCENE_KW.items():
        if any(k in blob for k in kws):
            brief["scene_type"] = brief["scene_type"] or scene
            break
    for pose, kws in (
        ("full_body", ["full body", "full-body", "full length"]),
        ("half_body", ["half body", "half-body", "waist up"]),
        ("close_up", ["close up", "close-up", "closeup"]),
    ):
        if any(k in blob for k in kws):
            brief["pose_type"] = pose
            break
    m = re.search(r"(\d+)\s*-\s*(\d+)\s*faces?", blob)
    if m:
        brief["min_faces"] = int(m.group(1))
        brief["max_faces"] = int(m.group(2))
    else:
        m = re.search(r"(\d+)\s*faces?", blob)
        if m:
            n = int(m.group(1))
            brief["min_faces"] = n
            brief["max_faces"] = n
    brief["source"] = "inferred"
    return brief


def build_slot_instructions(
    *,
    instruction_text: str | None,
    slot_brief: dict[str, Any] | None,
    slot_name: str | None = None,
) -> dict[str, Any]:
    """
    Build Slot.instructions per ATU→AGI contract:

      text, scene_type, must_include_roles, must_exclude_roles,
      min_faces, max_faces, pose_type, required_objects, chapter, brief
    """
    brief = normalize_slot_brief(slot_brief) if slot_brief else infer_brief_from_text(
        instruction_text, slot_name
    )
    if instruction_text and not brief.get("free_text"):
        brief["free_text"] = instruction_text.strip()
    text = (instruction_text or "").strip() or brief.get("free_text")
    return {
        "text": text,
        "brief": brief,
        "scene_type": brief.get("scene_type"),
        "chapter": brief.get("chapter"),
        "must_include_roles": list(brief.get("must_include_roles") or []),
        "must_exclude_roles": list(brief.get("must_exclude_roles") or []),
        "min_faces": brief.get("min_faces"),
        "max_faces": brief.get("max_faces"),
        "pose_type": brief.get("pose_type"),
        "required_objects": list(brief.get("required_objects") or []),
        "requirement": brief.get("requirement"),
        "shot_type": brief.get("shot_type"),
        "content_type": brief.get("content_type"),
        "compound_group": brief.get("compound_group"),
        "compound_fill": brief.get("compound_fill"),
        "compound_op": brief.get("compound_op"),
        "convention_version": "atu-slot-brief-v1",
    }


def rule_fields_from_instructions(instructions: dict[str, Any] | None) -> dict[str, Any]:
    """Extract SlotRule constructor kwargs from Slot.instructions."""
    ins = instructions or {}
    brief = ins.get("brief") if isinstance(ins.get("brief"), dict) else {}
    min_faces = ins.get("min_faces")
    if min_faces is None:
        min_faces = brief.get("min_faces")
    max_faces = ins.get("max_faces")
    if max_faces is None:
        max_faces = brief.get("max_faces")
    return {
        "must_include_roles": list(
            ins.get("must_include_roles") or brief.get("must_include_roles") or []
        ),
        "must_exclude_roles": list(
            ins.get("must_exclude_roles") or brief.get("must_exclude_roles") or []
        ),
        "min_faces": int(min_faces or 0),
        "max_faces": int(max_faces) if max_faces is not None else None,
        "pose_type": ins.get("pose_type") or brief.get("pose_type"),
        "required_objects": list(
            ins.get("required_objects") or brief.get("required_objects") or []
        ),
    }
