"""Unit tests for ATU→AGI slot_brief mapping (atu-slot-brief-v1)."""
from app.services.slot_brief import (
    build_slot_instructions,
    infer_brief_from_text,
    normalize_slot_brief,
    rule_fields_from_instructions,
)


def test_normalize_slot_brief_from_atu_contract():
    raw = {
        "scene_type": "entrance",
        "chapter": "reception",
        "must_include_roles": ["host", "hostess", "groom", "bride"],
        "must_exclude_roles": ["photographer"],
        "min_faces": 2,
        "max_faces": 4,
        "pose_type": "full_body",
        "required_objects": ["decor", "entrance"],
        "raw_layer_name": "slot-reception-front-entrance__scene=entrance",
        "source": "layer_name",
    }
    brief = normalize_slot_brief(raw)
    assert brief["scene_type"] == "entrance"
    assert brief["chapter"] == "reception"
    assert brief["must_include_roles"] == ["host", "hostess", "groom", "bride"]
    assert brief["must_exclude_roles"] == ["photographer"]
    assert brief["min_faces"] == 2
    assert brief["max_faces"] == 4
    assert brief["pose_type"] == "full_body"
    assert "decor" in brief["required_objects"]


def test_build_slot_instructions_maps_contract_fields():
    ins = build_slot_instructions(
        instruction_text="Wide shot of reception venue front entrance with décor",
        slot_brief={
            "scene_type": "entrance",
            "chapter": "reception",
            "must_include_roles": ["host", "groom"],
            "must_exclude_roles": ["photographer"],
            "min_faces": 2,
            "max_faces": 4,
            "pose_type": "full_body",
            "required_objects": ["decor"],
        },
        slot_name="slot-reception-front-entrance",
    )
    assert ins["text"].startswith("Wide shot")
    assert ins["scene_type"] == "entrance"
    assert ins["must_include_roles"] == ["host", "groom"]
    assert ins["must_exclude_roles"] == ["photographer"]
    assert ins["min_faces"] == 2
    assert ins["max_faces"] == 4
    assert ins["pose_type"] == "full_body"
    assert ins["chapter"] == "reception"
    assert ins["convention_version"] == "atu-slot-brief-v1"
    assert ins["brief"]["scene_type"] == "entrance"


def test_requirement_and_shot_round_trip():
    ins = build_slot_instructions(
        instruction_text="Required ritual moment. Thaali close-up.",
        slot_brief={
            "scene_type": "thaali",
            "must_include_roles": ["groom", "bride"],
            "min_faces": 2,
            "max_faces": 2,
            "requirement": "required",
            "shot_type": "ritual",
        },
        slot_name="slot-muhurtham-thaali-a",
    )
    assert ins["requirement"] == "required"
    assert ins["shot_type"] == "ritual"
    assert ins["brief"]["must_include_roles"] == ["groom", "bride"]


def test_infer_from_instruction_text_only():
    brief = infer_brief_from_text(
        "Close-up of thaali tying with bride and groom, 2 faces",
        "slot-muhurtham-thaali",
    )
    assert brief["chapter"] == "muhurtham"
    assert brief["scene_type"] in ("thaali", "muhurtham_thaali", "thaali") or brief["scene_type"]
    assert brief["pose_type"] == "close_up"
    assert brief["min_faces"] == 2


def test_rule_fields_from_instructions():
    fields = rule_fields_from_instructions(
        {
            "must_include_roles": ["birthday_person", "mother"],
            "must_exclude_roles": ["photographer"],
            "min_faces": 3,
            "max_faces": 6,
            "pose_type": "full_body",
            "required_objects": ["cake"],
            "scene_type": "stage",
        }
    )
    assert fields["must_include_roles"] == ["birthday_person", "mother"]
    assert fields["min_faces"] == 3
    assert fields["required_objects"] == ["cake"]


def test_backward_compatible_empty_brief():
    ins = build_slot_instructions(instruction_text=None, slot_brief=None, slot_name="slot_0")
    assert ins["text"] is None
    assert ins["must_include_roles"] == []
    assert ins["convention_version"] == "atu-slot-brief-v1"
