"""Map ATU catalog payloads into AGI templates without assuming a fixed pack.

The template library (ATU) is filtered by event, look, orientation and page size.
Slot content — roles, face counts, Required hints — is read from each template's
slot_brief. Nothing here lists specific PSD filenames or counts.
"""
from __future__ import annotations

from typing import Any

from .slot_brief import build_slot_instructions


def norm_orientation(value: str | None) -> str:
    v = (value or "").strip().lower()
    if v.startswith("port"):
        return "PORTRAIT"
    if v.startswith("land"):
        return "LANDSCAPE"
    return (value or "").upper()


def _blob(style: str | None) -> str:
    return (style or "").strip().lower().replace("_", " ").replace("-", " ")


def look_bucket(style: str | None) -> str:
    v = _blob(style)
    if not v:
        return "other"
    if v in ("both", "combined") or ("traditional" in v and "candid" in v):
        return "both"
    if any(k in v for k in ("traditional", "royal", "mandap", "heritage", "classic")):
        return "traditional"
    if any(k in v for k in ("candid", "lifestyle", "documentary")):
        return "candid"
    return "other"


def style_matches_look(style: str | None, look: str | None) -> bool:
    """Look filter. Untagged styles are not forced into a look."""
    if not look:
        return True
    family = look.strip().lower().replace("_", " ")
    bucket = look_bucket(style)
    if family in (
        "both",
        "combined",
        "traditional + candid",
        "traditional+candid",
        "traditional candid",
    ):
        return bucket in ("traditional", "candid", "both")
    if family == "traditional":
        return bucket in ("traditional", "both")
    if family == "candid":
        return bucket in ("candid", "both")
    return family in _blob(style)


def template_style(raw: dict) -> str | None:
    for key in ("style_family", "look", "style_type", "style"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def frame_from_atu_slot(slot: dict, canvas_w: float, canvas_h: float, index: int) -> dict[str, Any]:
    bbox = slot.get("bbox") or {}
    norm = slot.get("bbox_norm") or {}
    if norm:
        x = float(norm.get("x", 0)) * 100
        y = float(norm.get("y", 0)) * 100
        w = float(norm.get("w", norm.get("width", 0))) * 100
        h = float(norm.get("h", norm.get("height", 0))) * 100
    else:
        cw = float(canvas_w or 1) or 1
        ch = float(canvas_h or 1) or 1
        x = float(bbox.get("x", 0)) / cw * 100
        y = float(bbox.get("y", 0)) / ch * 100
        w = float(bbox.get("w", bbox.get("width", 0))) / cw * 100
        h = float(bbox.get("h", bbox.get("height", 0))) / ch * 100
    brief = slot.get("slot_brief") if isinstance(slot.get("slot_brief"), dict) else None
    name = str(slot.get("slot_name") or slot.get("slot_id") or f"slot_{index + 1}")
    instructions = build_slot_instructions(
        instruction_text=slot.get("instruction_text"),
        slot_brief=brief,
        slot_name=name,
    )
    if brief:
        instructions["sheet_index"] = brief.get("sheet_index")
        instructions["sheet_kind"] = brief.get("sheet_kind")
    if isinstance(slot.get("mask"), dict):
        instructions["mask"] = slot["mask"]
    return {
        "slot_id": name,
        "x_pct": x,
        "y_pct": y,
        "w_pct": w,
        "h_pct": h,
        "z_index": int(slot.get("z_index", index)),
        "instructions": instructions,
    }


def sheet_groups(detail: dict) -> list[tuple[int, list[dict], dict]]:
    """One group per physical sheet. Falls back to the flat slot list."""
    sheets = detail.get("sheets") or []
    groups: list[tuple[int, list[dict], dict]] = []
    if isinstance(sheets, list) and sheets:
        for i, sh in enumerate(sheets):
            if not isinstance(sh, dict):
                continue
            groups.append((int(sh.get("sheet_index", i)), list(sh.get("slots") or []), sh))
    if groups:
        return groups
    return [(0, list(detail.get("slots") or []), {})]


def compact_slot(slot: dict, canvas_w: float, canvas_h: float, index: int) -> dict[str, Any]:
    frame = frame_from_atu_slot(slot, canvas_w, canvas_h, index)
    ins = frame["instructions"]
    brief = ins.get("brief") if isinstance(ins.get("brief"), dict) else {}
    return {
        "slot_id": frame["slot_id"],
        "x_pct": frame["x_pct"],
        "y_pct": frame["y_pct"],
        "width_pct": frame["w_pct"],
        "height_pct": frame["h_pct"],
        "z_index": frame["z_index"],
        "instruction_text": ins.get("text"),
        "sheet_index": ins.get("sheet_index") if ins.get("sheet_index") is not None else brief.get("sheet_index"),
        "sheet_kind": ins.get("sheet_kind") or brief.get("sheet_kind"),
        "must_include_roles": list(ins.get("must_include_roles") or []),
        "must_exclude_roles": list(ins.get("must_exclude_roles") or []),
        "min_faces": ins.get("min_faces"),
        "max_faces": ins.get("max_faces"),
        "scene_type": ins.get("scene_type"),
        "chapter": ins.get("chapter"),
        "pose_type": ins.get("pose_type"),
        "required_objects": list(ins.get("required_objects") or []),
        "requirement": ins.get("requirement") or brief.get("requirement"),
        "shot_type": ins.get("shot_type") or brief.get("shot_type"),
        "label": brief.get("label") or ins.get("label"),
        "mask": ins.get("mask") if isinstance(ins.get("mask"), dict) else None,
    }
