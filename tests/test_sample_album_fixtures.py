"""Validate SAMPLE album fixtures cover core mechanism contracts."""
from __future__ import annotations

import json
from pathlib import Path

from app.services.slot_brief import build_slot_instructions, rule_fields_from_instructions

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sample_albums"

REQUIRED_KEYS = {
    "wedding",
    "reception",
    "engagement",
    "baby_shower",
    "valaikappu",
    "birthday",
    "corporate",
}


def test_catalog_has_all_event_samples():
    catalog = json.loads((FIXTURES / "catalog.json").read_text())
    keys = {s["key"] for s in catalog["samples"]}
    assert REQUIRED_KEYS <= keys
    assert catalog["convention"] == "atu-slot-brief-v1"


def test_each_sample_has_slots_roles_and_brief():
    for key in REQUIRED_KEYS:
        fixture = json.loads((FIXTURES / f"{key}.json").read_text())
        assert fixture["demo_mechanisms"]["templates_psd_slots"]
        assert fixture["demo_mechanisms"]["face_registration_roles"]
        assert fixture["demo_mechanisms"]["slot_briefing"]
        assert fixture["identities"], f"{key} missing identities"
        assert any(i.get("role_key") for i in fixture["identities"])
        slots = fixture["blueprint"]["slots"]
        assert len(slots) >= 3, f"{key} needs ≥3 slots"
        for slot in slots:
            assert slot.get("instruction_text"), f"{key}/{slot.get('slot_name')} missing instruction_text"
            brief = slot.get("slot_brief") or {}
            assert brief.get("scene_type") or brief.get("must_include_roles"), (
                f"{key}/{slot.get('slot_name')} empty slot_brief"
            )
            ins = build_slot_instructions(
                instruction_text=slot["instruction_text"],
                slot_brief=brief,
                slot_name=slot["slot_name"],
            )
            fields = rule_fields_from_instructions(ins)
            assert ins["convention_version"] == "atu-slot-brief-v1"
            assert fields["min_faces"] >= 0


def test_reception_entrance_and_couple_vs_group():
    fixture = json.loads((FIXTURES / "reception.json").read_text())
    by_name = {s["slot_name"]: s for s in fixture["blueprint"]["slots"]}
    entrance = by_name["slot-reception-front-entrance"]
    assert entrance["slot_brief"]["scene_type"] == "entrance"
    assert "groom" in entrance["slot_brief"]["must_include_roles"]
    assert entrance["slot_brief"]["min_faces"] == 2
    couple = by_name["slot-reception-stage-couple"]
    assert couple["slot_brief"]["min_faces"] == 2
    assert couple["slot_brief"]["max_faces"] == 2


def test_valaikappu_uses_baby_shower_pack_but_ritual_slots():
    fixture = json.loads((FIXTURES / "valaikappu.json").read_text())
    assert fixture["role_pack_slug"] == "baby_shower"
    assert fixture["event_type_slug"] == "valaikappu"
    names = [s["slot_name"] for s in fixture["blueprint"]["slots"]]
    assert any("bangle" in n for n in names)
    roles = {i["role_key"] for i in fixture["identities"]}
    assert "expectant_mother" in roles
    assert "bangle_ritual_lead" in roles


def test_birthday_and_corporate_are_non_wedding():
    bday = json.loads((FIXTURES / "birthday.json").read_text())
    corp = json.loads((FIXTURES / "corporate.json").read_text())
    assert bday["role_pack_slug"] == "birthday"
    assert "birthday_person" in {i["role_key"] for i in bday["identities"]}
    assert corp["role_pack_slug"] == "corporate"
    assert "ceo" in {i["role_key"] for i in corp["identities"]}
    assert "groom" not in {i["role_key"] for i in corp["identities"]}
