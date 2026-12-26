"""
Clone Drive 15×28 Rectangle geometries across every product event × style family.

Real PSD frames remain source of truth: slots keep needs_briefing / empty briefs.
Wedding + candid keeps the original fixture UUIDs from fixtures/real_psd_pack/catalog.json.
"""
from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path
from typing import Any

from app.template_library.events import EVENT_KEYS, EVENT_PACKS

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "real_psd_pack"

# Distinct from SAMPLE (a111…) and LIBRARY (b222…).
REAL_ALL_EVENTS_UUID_NS = uuid.UUID("c3333333-3333-4333-8333-333333333333")

GEOMETRY_KEYS: tuple[str, ...] = (
    "15x28-1_1",
    "15x28-1_5",
    "15x28-1_6",
    "15x28-1_9",
    "15x28-1_10",
)

STYLE_FAMILIES: tuple[str, ...] = ("traditional", "candid")

EXPECTED_SLOTS: dict[str, int] = {
    "15x28-1_1": 1,
    "15x28-1_5": 4,
    "15x28-1_6": 9,
    "15x28-1_9": 14,
    "15x28-1_10": 5,
}


def load_base_catalog(fixtures: Path | None = None) -> dict[str, Any]:
    root = fixtures or FIXTURES
    catalog_path = root / "catalog.json"
    if not catalog_path.exists():
        raise FileNotFoundError(f"Missing base catalog: {catalog_path}")
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def geometry_template_id(base_catalog: dict[str, Any], geometry_key: str) -> str:
    """Original wedding/candid fixture id for a geometry sheet (backward compatible)."""
    for sample in base_catalog.get("samples") or []:
        if sample.get("key") == geometry_key:
            return str(sample["id"])
    raise KeyError(f"Geometry key not in base catalog: {geometry_key}")


def real_gambit_template_id(event_key: str, style_family: str, geometry_key: str) -> str:
    """Stable UUID5 for cloned Gambits (non wedding+candid originals)."""
    return str(
        uuid.uuid5(
            REAL_ALL_EVENTS_UUID_NS,
            f"atu-real-gambit:{event_key}:{style_family}:{geometry_key}",
        )
    )


def resolve_template_id(
    event_key: str,
    style_family: str,
    geometry_key: str,
    *,
    base_catalog: dict[str, Any] | None = None,
) -> str:
    """Wedding + candid keeps original fixture UUIDs; everything else is uuid5."""
    if event_key == "wedding" and style_family == "candid":
        catalog = base_catalog if base_catalog is not None else load_base_catalog()
        return geometry_template_id(catalog, geometry_key)
    return real_gambit_template_id(event_key, style_family, geometry_key)


def load_geometry_blueprint(geometry_key: str, fixtures: Path | None = None) -> dict[str, Any]:
    root = fixtures or FIXTURES
    path = root / geometry_key / "blueprint.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing geometry blueprint: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _event_display_title(event_key: str) -> str:
    pack = EVENT_PACKS.get(event_key)
    if pack:
        return pack.event_type
    return event_key.replace("_", " ").title()


def clone_blueprint_for(
    geometry_key: str,
    event_key: str,
    style_family: str,
    *,
    fixtures: Path | None = None,
    base_catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Adapt one geometry blueprint for an event × style_family.

    Does NOT invent who/what briefs — preserves needs_briefing slots.
    """
    if style_family not in STYLE_FAMILIES:
        raise ValueError(f"style_family must be one of {STYLE_FAMILIES}, got {style_family!r}")
    if event_key not in EVENT_PACKS:
        raise ValueError(f"Unknown event_key: {event_key}")

    catalog = base_catalog if base_catalog is not None else load_base_catalog(fixtures)
    src = load_geometry_blueprint(geometry_key, fixtures)
    bp = copy.deepcopy(src)

    template_id = resolve_template_id(
        event_key, style_family, geometry_key, base_catalog=catalog
    )
    family_label = style_family.title()
    event_title = _event_display_title(event_key)
    sheet_label = geometry_key.replace("15x28-", "sheet ")

    bp["template_id"] = template_id
    # Catalog filter uses lowercase slug (matches PR #6 wedding pack + GET examples).
    bp["event_type"] = event_key
    bp["style_family"] = style_family
    bp["style_type"] = f"{style_family}-drive-15x28"
    bp["sheet_size"] = "15x28"
    bp["resolution_dpi"] = int(bp.get("resolution_dpi") or 300)
    bp["color_mode"] = bp.get("color_mode") or "RGB"
    bp["bit_depth"] = int(bp.get("bit_depth") or 16)
    bp["orientation"] = bp.get("orientation") or "landscape"
    bp["library_key"] = f"real-psd-{style_family}-15x28/{event_key}/{geometry_key}"
    bp["pack"] = "drive-15X28-all-events"
    bp["title"] = f"{family_label} 15×28 — {event_title} — {sheet_label}"
    bp["notes"] = (
        "Geometry cloned from Drive 15X28 Rectangle shape frames; "
        "briefs intentionally empty (needs_briefing). "
        f"Adapted for event_type={event_key}, style_family={style_family}."
    )

    # Ensure every slot still needs briefing — never invent roles.
    for slot in bp.get("slots") or []:
        slot["instruction_text"] = None
        brief = slot.get("slot_brief") or {}
        brief["needs_briefing"] = True
        brief["source"] = brief.get("source") or "shape_frame"
        # Drop any invented role fields if present.
        for drop in (
            "must_include_roles",
            "min_faces",
            "max_faces",
            "scene_type",
            "chapter",
            "pose_type",
            "required_objects",
        ):
            brief.pop(drop, None)
        slot["slot_brief"] = brief

    return bp


def expand_samples(
    *,
    fixtures: Path | None = None,
    events: tuple[str, ...] | None = None,
    style_families: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Build catalog sample rows for every event × style × geometry."""
    catalog = load_base_catalog(fixtures)
    event_keys = events or EVENT_KEYS
    families = style_families or STYLE_FAMILIES
    samples: list[dict[str, Any]] = []

    base_by_key = {s["key"]: s for s in (catalog.get("samples") or [])}

    for event_key in event_keys:
        for style_family in families:
            for geometry_key in GEOMETRY_KEYS:
                base = base_by_key[geometry_key]
                template_id = resolve_template_id(
                    event_key, style_family, geometry_key, base_catalog=catalog
                )
                slot_count = int(base.get("slot_count") or EXPECTED_SLOTS[geometry_key])
                samples.append(
                    {
                        "key": f"{event_key}/{style_family}/{geometry_key}",
                        "geometry_key": geometry_key,
                        "id": template_id,
                        "title": (
                            f"{style_family.title()} 15×28 — "
                            f"{_event_display_title(event_key)} — "
                            f"{geometry_key.replace('15x28-', 'sheet ')}"
                        ),
                        "event_type": event_key,
                        "style_family": style_family,
                        "sheet_size": "15x28",
                        "resolution_dpi": 300,
                        "bit_depth": 16,
                        "color_mode": "RGB",
                        "slot_count": slot_count,
                        "source_psd": base.get("source_psd"),
                        "preserves_original_id": event_key == "wedding"
                        and style_family == "candid",
                    }
                )
    return samples


def build_all_events_catalog(
    *,
    fixtures: Path | None = None,
    events: tuple[str, ...] | None = None,
    style_families: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Full catalog JSON for all-events Gambit readiness."""
    base = load_base_catalog(fixtures)
    event_keys = events or EVENT_KEYS
    families = style_families or STYLE_FAMILIES
    samples = expand_samples(
        fixtures=fixtures, events=event_keys, style_families=families
    )
    slot_total = sum(int(s["slot_count"]) for s in samples)

    # Per event × style × size counts for docs / AGI readiness table.
    matrix: dict[str, Any] = {}
    for event_key in event_keys:
        matrix[event_key] = {}
        for style_family in families:
            rows = [
                s
                for s in samples
                if s["event_type"] == event_key and s["style_family"] == style_family
            ]
            matrix[event_key][style_family] = {
                "15x28": {
                    "resolution_dpi": 300,
                    "bit_depth": 16,
                    "color_mode": "RGB",
                    "templates": len(rows),
                    "slots": sum(int(s["slot_count"]) for s in rows),
                    "geometry_keys": [s["geometry_key"] for s in rows],
                }
            }

    return {
        "pack": "drive-15X28-all-events",
        "source_pack": base.get("pack") or "drive-15X28-candid",
        "drive_file_id": base.get("drive_file_id"),
        "note": (
            "Five Drive 15×28 Rectangle geometries cloned for every product event "
            "as Candid + Traditional. Slots stay needs_briefing (no invented briefs). "
            "Wedding Candid ids preserve the original fixture UUIDs."
        ),
        "sheet_size": "15x28",
        "resolution_dpi": 300,
        "color_mode": "RGB",
        "bit_depth": 16,
        "canvas_px": base.get("canvas_px") or [8400, 4500],
        "events": list(event_keys),
        "style_families": list(families),
        "geometry_keys": list(GEOMETRY_KEYS),
        "template_count": len(samples),
        "slot_count_total": slot_total,
        "templates_per_event_style_size": 5,
        "matrix": matrix,
        "samples": samples,
        "library_volume": {
            "note": (
                "Run LIBRARY generator for ~50 multi-sheet templates per event "
                "(separate sheet sizes / authored briefs)."
            ),
            "command": "python -m scripts.generate_template_library --count 50",
            "seed": "python -m scripts.seed_template_library",
            "templates_per_event_target": 50,
        },
    }


def materialize_all_events_catalog(
    out_path: Path | None = None,
    *,
    fixtures: Path | None = None,
) -> dict[str, Any]:
    """Write fixtures/real_psd_pack/all_events_catalog.json."""
    root = fixtures or FIXTURES
    catalog = build_all_events_catalog(fixtures=root)
    path = out_path or (root / "all_events_catalog.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    return catalog


__all__ = [
    "EXPECTED_SLOTS",
    "FIXTURES",
    "GEOMETRY_KEYS",
    "REAL_ALL_EVENTS_UUID_NS",
    "STYLE_FAMILIES",
    "build_all_events_catalog",
    "clone_blueprint_for",
    "expand_samples",
    "geometry_template_id",
    "load_base_catalog",
    "load_geometry_blueprint",
    "materialize_all_events_catalog",
    "real_gambit_template_id",
    "resolve_template_id",
]
