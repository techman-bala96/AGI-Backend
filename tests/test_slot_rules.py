"""Slot rules: PSD values stay visible, and UI values override them."""
from app.services.slot_rules import (
    apply_overrides,
    file_slot_views,
    parse_rules_import,
    roles_for_event,
    rules_to_csv,
    sentences_for,
)


def _blueprint():
    return {
        "canvas": {"width": 1000, "height": 500},
        "slots": [
            {
                "slot_name": "entrance",
                "bbox": {"x": 0, "y": 0, "w": 400, "h": 500},
                "slot_brief": {
                    "source": "layer_name",
                    "must_include_roles": ["bride"],
                    "requirement": "optional",
                    "required_objects": [],
                },
            },
            {
                "slot_name": "lamp",
                "bbox": {"x": 100, "y": 100, "w": 200, "h": 200},
                "slot_brief": {"source": "shape_frame", "needs_briefing": True},
            },
        ],
    }


def test_ui_value_overrides_the_layer_name_and_is_marked():
    blueprint, missing = apply_overrides(
        _blueprint(),
        [{"slot_name": "entrance", "roles": ["bride", "groom"], "requirement": "required"}],
    )
    assert missing == []
    view = file_slot_views(blueprint)[0]
    assert view["effective"]["roles"] == ["bride", "groom"]
    assert view["effective"]["requirement"] == "required"
    assert view["field_sources"]["roles"] == "ui"
    assert view["auto"]["roles"] == ["bride"]
    assert view["field_sources"]["subject_tags"] == "layer_name"


def test_shape_slot_starts_empty():
    view = file_slot_views(_blueprint())[1]
    assert view["read_from"] == "shape"
    assert view["field_sources"]["roles"] == "empty"
    assert view["highlight"]["w_pct"] == 20.0


def test_face_registries_follow_the_event():
    wedding = {role["key"] for role in roles_for_event("wedding")}
    corporate = {role["key"] for role in roles_for_event("corporate")}
    assert "bride" in wedding and "bride" not in corporate
    assert "ceo" in corporate and "ceo" not in wedding
    assert roles_for_event("not-an-event") == []


def test_save_problems_are_sentences():
    blueprint, _missing = apply_overrides(
        _blueprint(),
        [{"slot_name": "lamp", "requirement": "required", "roles": ["emperor"], "shot_type": "detail"}],
    )
    text = " ".join(sentences_for("spread.psd", file_slot_views(blueprint), "wedding", []))
    assert "role 'emperor'" in text
    assert "face registry" in text
    assert "detail shot but has no subject tag" in text


def test_csv_round_trip_keeps_subject_tags():
    document = {
        "files": [
            {
                "file_id": 4,
                "filename": "a.psd",
                "slots": [
                    {
                        "slot_name": "lamp",
                        "effective": {
                            "roles": [],
                            "exclude": [],
                            "requirement": "required",
                            "subject_tags": ["vilakku", "flowers"],
                            "compound_op": "none",
                            "shot_type": "detail",
                            "pose_type": None,
                            "min_faces": 0,
                            "max_faces": 0,
                            "crosses_fold": False,
                        },
                    }
                ],
            }
        ]
    }
    rows, extra = parse_rules_import(rules_to_csv(document["files"]).encode(), "text/csv")
    assert extra == []
    assert rows[0]["slot_name"] == "lamp"
    assert "vilakku" in rows[0]["subject_tags"]
