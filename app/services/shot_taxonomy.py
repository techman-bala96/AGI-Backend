"""Shot type and required-person checks. The taxonomy file is the default list.

An admin override on a slot replaces the chapter default. The classifier does
not special-case one event.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_PATH = Path(__file__).resolve().parents[1] / "data" / "event_shot_taxonomy.json"


@lru_cache(maxsize=1)
def taxonomy() -> dict:
    return json.loads(_PATH.read_text(encoding="utf-8"))


def shot_types() -> dict[str, dict]:
    return dict(taxonomy().get("shot_types") or {})


def chapters_for(event: str) -> list[dict]:
    body = (taxonomy().get("events") or {}).get(event) or {}
    return list(body.get("chapters") or [])


def chapter_rule(event: str, chapter: str) -> dict | None:
    for row in chapters_for(event):
        if row.get("chapter") == chapter:
            return row
    return None


def classify_shot(labels: set[str] | list[str], face_count: int, pose: str | None = None) -> str:
    """Zero-shot stand-in: subject tags, then face count and pose. CLIP labels go in `labels`."""
    have = {str(label).strip().lower().replace("-", "_").replace(" ", "_") for label in labels if label}
    best_name = ""
    best_score = 0
    for name, spec in shot_types().items():
        score = 0
        cues = [str(cue).lower().replace(" ", "_") for cue in spec.get("cues") or []]
        tags = [str(tag).lower() for tag in spec.get("subject_tags") or []]
        if tags and all(tag in have for tag in tags):
            score += 4
        elif any(cue in have or any(cue in label for label in have) for cue in cues + tags):
            score += 2
        minimum = spec.get("min_faces")
        maximum = spec.get("max_faces")
        if minimum is not None and face_count < int(minimum):
            continue
        if maximum is not None and face_count > int(maximum):
            continue
        if minimum is not None and face_count >= int(minimum):
            score += 1
        if score > best_score:
            best_name, best_score = name, score
    if best_name:
        return best_name
    if pose and "candid" in pose.lower() and face_count >= 1:
        return "candid"
    if face_count >= 3:
        return "group_photo"
    if face_count == 2:
        return "couple_portrait"
    if face_count == 1:
        return "portrait"
    return "details_props"


def shots_match(wanted: str | None, predicted: str | None) -> bool:
    if not wanted:
        return True
    if not predicted:
        return False
    if wanted == predicted:
        return True
    spec = shot_types().get(wanted) or {}
    return predicted in set(spec.get("also_accepts") or [])


def missing_required_people(required: list[str] | None, present: set[str] | list[str]) -> list[str]:
    have = {str(role).strip().lower().replace("-", "_") for role in present if role}
    return [role for role in (required or []) if role not in have]


def assignment_problems(
    *,
    wanted_shot: str | None,
    predicted_shot: str | None,
    required_roles: list[str] | None,
    present_roles: set[str] | list[str],
) -> list[str]:
    problems = []
    if wanted_shot and not shots_match(wanted_shot, predicted_shot):
        problems.append(
            f"Shot type mismatch: the slot needs {wanted_shot} and the photograph was classified as {predicted_shot or 'unknown'}."
        )
    missing = missing_required_people(required_roles, present_roles)
    if missing:
        problems.append(
            "Missing required person: " + ", ".join(missing) + "."
        )
    return problems
