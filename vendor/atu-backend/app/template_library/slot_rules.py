"""Slot rules for step 06, before album photo upload.

A Required slot stays Required only when every listed role is in the face
registry and the number of registered people who may fill the slot is at
least ``min_people``. If a role is missing or the count is short, that slot
becomes Optional and the template is flagged. Upload is still allowed; the
flag tells the photographer what to register.
"""
from __future__ import annotations

import csv
import io
from typing import Any

from app.template_library.role_registry import (
    ROLE_REGISTRY,
    SHOT_LABELS,
    human_slot_label,
    role_public,
    roles_allowed,
    roles_for,
)
from app.template_library.spread_library import SpreadTemplate, get_spread

MISSING_ROLE_POLICY = "downgrade_to_optional_and_flag_template"


def slot_rule_dict(template: SpreadTemplate, slot_index: int) -> dict[str, Any]:
    slot = template.slots[slot_index]
    meta = slot.metadata
    role_keys = list(meta.get("roles") or [])
    allowed = roles_allowed(template.event_key, role_keys)
    shot = slot.shot_type
    label = meta.get("label") or human_slot_label(
        template.event_key, meta.get("chapter"), role_keys, shot
    )
    return {
        "slot_id": slot.slot_name,
        "label": label,
        "roles": role_keys,
        "roles_allowed": allowed,
        "role_details": [role_public(template.event_key, key) for key in role_keys],
        "min_people": int(meta.get("min_faces") or 0),
        "max_people": int(meta.get("max_faces") or 0),
        "requirement": slot.requirement,
        "shot_type": shot,
        "shot_label": SHOT_LABELS.get(shot, shot),
        "chapter": meta.get("chapter"),
        "scene_type": meta.get("scene_type"),
    }


def template_slot_rules(template: SpreadTemplate) -> dict[str, Any]:
    return {
        "template_id": template.template_id,
        "event_key": template.event_key,
        "event_type": template.event_type,
        "look": template.look,
        "look_label": template.look_label,
        "orientation": template.orientation,
        "sheet_size": template.sheet_size,
        "role_registry": [
            {
                "key": role.key,
                "label": role.label,
                "tamil": role.tamil,
                "group": role.group,
                "album_required": role.album_required,
            }
            for role in roles_for(template.event_key)
        ],
        "policy": {
            "missing_role": MISSING_ROLE_POLICY,
            "short_count": MISSING_ROLE_POLICY,
            "upload_allowed_when_flagged": True,
            "summary": (
                "Before photo upload, every Required slot must have its roles "
                "registered and at least min_people matching faces. If a role "
                "is missing or the count is short, that slot becomes Optional "
                "and the template is flagged. Upload can continue."
            ),
        },
        "slots": [slot_rule_dict(template, index) for index in range(len(template.slots))],
    }


def _counts(registered: dict[str, int] | list[str] | None) -> dict[str, int]:
    if registered is None:
        return {}
    if isinstance(registered, dict):
        return {str(key): int(value) for key, value in registered.items()}
    counts: dict[str, int] = {}
    for key in registered:
        counts[str(key)] = counts.get(str(key), 0) + 1
    return counts


def evaluate_slot(rule: dict[str, Any], registered: dict[str, int]) -> dict[str, Any]:
    """Apply the missing-role policy to one slot."""
    roles = list(rule.get("roles") or [])
    allowed = list(rule.get("roles_allowed") or roles)
    minimum = int(rule.get("min_people") or 0)
    maximum = int(rule.get("max_people") or 0)
    requirement = rule.get("requirement") or "optional"
    missing = [key for key in roles if registered.get(key, 0) < 1]
    pool = allowed or roles
    registered_count = sum(registered.get(key, 0) for key in pool) if pool else 0
    if minimum == 0 and not roles:
        status = "ready"
        effective = "optional"
        flagged = False
    elif missing:
        status = "missing_roles"
        effective = "optional"
        flagged = requirement == "required"
    elif requirement == "required" and registered_count < minimum:
        status = "short_count"
        effective = "optional"
        flagged = True
    else:
        status = "ready"
        effective = requirement
        flagged = False
    evaluated = dict(rule)
    evaluated.update(
        {
            "status": status,
            "requirement_effective": effective,
            "flagged": flagged,
            "missing_roles": missing,
            "registered_count": registered_count,
            "count_ok": (not pool and minimum == 0) or (registered_count >= minimum and (maximum == 0 or True)),
        }
    )
    if maximum and registered_count > maximum:
        evaluated["note"] = (
            f"The registry has {registered_count} people who may fill this slot. "
            f"The photograph itself must show {minimum}–{maximum}."
        )
    return evaluated


def evaluate_template_rules(
    template: SpreadTemplate,
    registered: dict[str, int] | list[str] | None,
) -> dict[str, Any]:
    payload = template_slot_rules(template)
    counts = _counts(registered)
    if registered is None:
        for slot in payload["slots"]:
            slot["status"] = "unbound"
            slot["requirement_effective"] = slot["requirement"]
            slot["flagged"] = False
            slot["missing_roles"] = []
            slot["registered_count"] = None
        payload["template_status"] = "unbound"
        payload["upload_allowed"] = False
        payload["warnings"] = ["Register faces before judging slot rules."]
        return payload
    evaluated = [evaluate_slot(slot, counts) for slot in payload["slots"]]
    flagged_slots = [slot for slot in evaluated if slot["flagged"]]
    payload["slots"] = evaluated
    payload["template_status"] = "flagged" if flagged_slots else "ready"
    payload["upload_allowed"] = True
    payload["warnings"] = [
        f"{slot['label']} needs {', '.join(slot['missing_roles']) or 'more registered people'} "
        f"and is Optional until then."
        for slot in flagged_slots
    ]
    payload["registered_roles"] = counts
    return payload


def rules_for_template_id(
    template_id: str,
    registered: dict[str, int] | list[str] | None = None,
) -> dict[str, Any] | None:
    template = get_spread(template_id)
    if template is None:
        return None
    return evaluate_template_rules(template, registered)


def registry_export() -> dict[str, Any]:
    return {
        "events": {
            event: [
                {
                    "key": role.key,
                    "label": role.label,
                    "tamil": role.tamil,
                    "group": role.group,
                    "album_required": role.album_required,
                }
                for role in roles
            ]
            for event, roles in ROLE_REGISTRY.items()
        },
        "policy": {
            "missing_role": MISSING_ROLE_POLICY,
            "short_count": MISSING_ROLE_POLICY,
            "upload_allowed_when_flagged": True,
        },
    }


def registry_csv() -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["event", "key", "label", "tamil", "group", "album_required"],
    )
    writer.writeheader()
    for event, roles in ROLE_REGISTRY.items():
        for role in roles:
            writer.writerow(
                {
                    "event": event,
                    "key": role.key,
                    "label": role.label,
                    "tamil": role.tamil,
                    "group": role.group,
                    "album_required": "yes" if role.album_required else "no",
                }
            )
    return buffer.getvalue()
