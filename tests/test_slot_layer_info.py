"""Slot layer info (placing / rule / edit): parser, template-set views, admin and album edit APIs."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.slot_layer_info import parse_layer_info
from app.services.slot_rules import file_slot_views, layer_info_view
from app.services.template_set_service import TemplateSetService, frames_from_blueprint

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "slot_layer_info_golden.json"


def golden() -> list[tuple[str, str, str]]:
    return [(k, base, info) for k, (base, info) in json.loads(GOLDEN.read_text()).items()]


@pytest.mark.parametrize("slot_id,base,info", golden())
def test_all_38_golden_strings(slot_id, base, info):
    parsed = parse_layer_info(f"{base} || {info}", event="wedding")
    assert parsed["valid"], (slot_id, parsed["errors"])
    assert parsed["canonical"] == info


def test_golden_count():
    assert len(golden()) == 38


@pytest.mark.parametrize(
    "name",
    ["x || rule: bride+groom(1)", "x || edit: sepia", "x || mood: calm", "x || rule: none(3)", "x || rule: uncle"],
)
def test_malformed(name):
    parsed = parse_layer_info(name, event="wedding")
    assert parsed["has_info"] and not parsed["valid"] and parsed["errors"]


def test_parser_matches_template_service_copy():
    atu = ROOT.parent / "ATU-Backend" / "app" / "slot_layer_info.py"
    if not atu.exists():
        pytest.skip("template service checkout not beside this one")
    ours = ROOT / "app" / "services" / "slot_layer_info.py"
    assert hashlib.sha256(atu.read_bytes()).hexdigest() == hashlib.sha256(ours.read_bytes()).hexdigest()


def _blueprint() -> dict:
    friends = parse_layer_info("Rectangle 1 || placing: friends group (wide) | rule: frd(4-6) | edit: natural")
    return {
        "event_type": "wedding",
        "canvas": {"width": 8400, "height": 4500},
        "slots": [
            {"slot_name": "slot-rectangle-1", "bbox": {"x": 0, "y": 0, "w": 4200, "h": 4500}, "layer_info": friends,
             "slot_brief": {"raw_layer_name": "Rectangle 1 || placing: friends group (wide) | rule: frd(4-6) | edit: natural"}},
            # Older blueprint: no parsed info, only the raw name.
            {"slot_name": "slot-layer-1", "bbox": {"x": 4200, "y": 0, "w": 4200, "h": 4500},
             "slot_brief": {"raw_layer_name": "Layer 1 || placing: couple (wide) | rule: bride+groom(2) | edit: b&w"}},
            # No info at all.
            {"slot_name": "slot-rectangle-4", "bbox": {"x": 100, "y": 100, "w": 400, "h": 400}, "slot_brief": {"raw_layer_name": "Rectangle 4"}},
        ],
    }


def test_views_carry_layer_info_and_fall_back_to_raw_names():
    views = {view["slot_name"]: view for view in file_slot_views(_blueprint(), "wedding")}
    assert views["slot-rectangle-1"]["layer_info"]["effective"]["rule"]["text"] == "frd(4-6)"
    assert views["slot-rectangle-1"]["layer_info"]["source"] == "psd"
    assert views["slot-layer-1"]["layer_info"]["effective"]["edit"]["preset"] == "b&w"
    assert views["slot-rectangle-4"]["layer_info"]["source"] == "none"
    assert views["slot-rectangle-4"]["layer_info"]["effective"]["valid"] is True


def test_override_precedence_album_over_template_over_psd():
    blueprint = _blueprint()
    slot = blueprint["slots"][0]
    admin = parse_layer_info("placing: groom with friends | rule: groom+frd(3-5) | edit: warm tone")
    blueprint["slot_layer_info_overrides"] = {"slot-rectangle-1": admin}
    assert layer_info_view(slot, blueprint)["source"] == "template"
    album = parse_layer_info("placing: friends only | rule: frd(2) | edit: natural")
    view = layer_info_view(slot, blueprint, album_override=album)
    assert view["source"] == "album" and view["effective"]["rule"]["text"] == "frd(2)"
    assert view["psd"]["rule"]["text"] == "frd(4-6)"


def test_album_frames_copy_the_effective_layer_info():
    frames = {frame["slot_id"]: frame for frame in frames_from_blueprint(_blueprint())}
    assert frames["slot-rectangle-1"]["instructions"]["layer_info"]["rule"]["text"] == "frd(4-6)"
    assert frames["slot-rectangle-4"]["instructions"]["layer_info"] is None


class _Sets:
    def __init__(self, row):
        self.row = row
        self.commits = 0

    async def get(self, set_id):
        return self.row if set_id == self.row.id else None

    async def commit(self):
        self.commits += 1


def _service():
    file = SimpleNamespace(id=7, filename="1 (1).psd", status="accepted", blueprint=_blueprint())
    row = SimpleNamespace(id=3, files=[file], event_slug="wedding", version=1, status="published")
    sets = _Sets(row)
    return TemplateSetService(sets), sets, file


def test_admin_edit_saves_validates_and_resets():
    svc, sets, file = _service()
    out = asyncio.run(svc.save_layer_info(3, 7, "slot-rectangle-1", {"placing": "Groom with friends", "rule": "Groom + Friends (3-5)", "edit": "warm"}))
    assert out["layer_info"]["source"] == "template"
    assert out["layer_info"]["effective"]["canonical"] == "placing: Groom with friends | rule: groom+frd(3-5) | edit: warm tone"
    assert out["layer_info"]["effective"]["base_name"] == "Rectangle 1"
    assert file.blueprint["slot_layer_info_overrides"]["slot-rectangle-1"]["valid"]
    assert sets.row.version == 2 and sets.row.status == "published"

    with pytest.raises(HTTPException) as bad:
        asyncio.run(svc.save_layer_info(3, 7, "slot-rectangle-1", {"placing": "x", "rule": "bride+groom(1)", "edit": "natural"}))
    assert bad.value.status_code == 422 and bad.value.detail["errors"][0]["field"] == "rule"

    with pytest.raises(HTTPException) as missing:
        asyncio.run(svc.save_layer_info(3, 7, "nope", {"rule": "none"}))
    assert missing.value.status_code == 404

    reset = asyncio.run(svc.save_layer_info(3, 7, "slot-rectangle-1", {"reset": True}))
    assert reset["layer_info"]["source"] == "psd"


class _Db:
    def __init__(self, album, slot):
        self.album, self.slot = album, slot

    async def get(self, model, key):
        return self.album if key == self.album.id else None

    async def execute(self, _query):
        slot = self.slot
        return SimpleNamespace(scalar_one_or_none=lambda: slot)

    async def commit(self):
        pass

    async def refresh(self, _obj):
        pass


def test_album_edit_is_per_album_and_owner_only():
    from app.services.album_layer_info import get_album_slot_layer_info, save_album_slot_layer_info

    template = parse_layer_info("Rectangle 1 || placing: friends group (wide) | rule: frd(4-6) | edit: natural")
    slot = SimpleNamespace(id=11, slot_id_in_layout="slot-rectangle-1", instructions={"layer_info": template})
    album = SimpleNamespace(id=5, user_id=42)
    owner = SimpleNamespace(id=42, role="CLIENT")
    db = _Db(album, slot)

    view = asyncio.run(get_album_slot_layer_info(db, owner, 5, 11))
    assert view["source"] == "template"
    saved = asyncio.run(save_album_slot_layer_info(db, owner, 5, 11, {"placing": "groom and Sam", "rule": "groom+frd(2)", "edit": "natural"}))
    assert saved["source"] == "album"
    assert saved["template"]["rule"]["text"] == "frd(4-6)"
    assert saved["effective"]["rule"]["text"] == "groom+frd(2)"

    with pytest.raises(HTTPException) as bad:
        asyncio.run(save_album_slot_layer_info(db, owner, 5, 11, {"rule": "frd(0)"}))
    assert bad.value.status_code == 422

    stranger = SimpleNamespace(id=99, role="CLIENT")
    with pytest.raises(HTTPException) as denied:
        asyncio.run(save_album_slot_layer_info(db, stranger, 5, 11, {"rule": "none"}))
    assert denied.value.status_code == 403

    back = asyncio.run(save_album_slot_layer_info(db, owner, 5, 11, {"reset": True}))
    assert back["source"] == "template"
