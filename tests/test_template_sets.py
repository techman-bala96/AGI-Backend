"""Admin template sets: category, ingest, quality gate, and who may call them."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.access import assert_role
from app.services.admin_quality_gate import filled_problems, structural_problems
from app.services.ingest_messages import explain_failure
from app.services.psd_ingest import atu_backend_path, ingest_psd
from app.services.template_set_catalog import CategoryError, parse_category
from app.services.template_set_service import choose_template_source, psd_members
from app.services.auth_service import AuthService


def test_category_rejects_unknown_event():
    with pytest.raises(CategoryError):
        parse_category(event="not_an_event", look="traditional", orientation="landscape", size="15x28")


def test_category_accepts_every_look():
    parsed = parse_category(event="Wedding", look="both", orientation="LANDSCAPE", size="15x28")
    assert parsed == {
        "event": "wedding",
        "look": "traditional_candid",
        "orientation": "landscape",
        "size": "15x28",
    }


def test_published_sets_replace_the_builtin_library():
    source, rows = choose_template_source([{"id": "set:1"}], [{"id": "atu:9"}])
    assert source == "admin" and rows == [{"id": "set:1"}]
    source, rows = choose_template_source([], [{"id": "atu:9"}])
    assert source == "builtin" and rows == [{"id": "atu:9"}]


def test_zip_and_loose_psd_are_accepted_and_other_files_are_not():
    archive = _zip({"one.psd": b"psd", "notes.txt": b"skip", "nested/two.psd": b"psd2"})
    members = psd_members([("pack.zip", archive), ("extra.psd", b"psd3")])
    assert [name for name, _payload in members] == ["one.psd", "two.psd", "extra.psd"]
    with pytest.raises(HTTPException):
        psd_members([("picture.jpg", b"jpeg")])


def test_a_python_traceback_becomes_a_plain_sentence():
    raw = (
        'Traceback (most recent call last):\n'
        '  File "/agent/repos/ATU-Backend/app/blueprint.py", line 421, in extract_psd_blueprint\n'
        "OSError: Failed to read data section: read=9, expected=26."
    )
    message = explain_failure(raw)
    assert "Traceback" not in message
    assert ".py" not in message
    assert "Photoshop PSD" in message
    assert message.endswith(".")


def test_structural_gate_flags_the_wrong_canvas_and_a_broken_mask():
    problems = structural_problems(
        {
            "canvas": {"width": 100, "height": 100},
            "resolution_dpi": 72,
            "slots": [
                {
                    "slot_name": "hero",
                    "bbox": {"x": 0, "y": 0, "w": 10, "h": 10},
                    "mask_type": "vector",
                    "vector_path": None,
                    "slot_brief": {"requirement": "required"},
                }
            ],
        },
        {"event": "wedding", "look": "traditional", "orientation": "landscape", "size": "15x28"},
    )
    assert any("canvas" in item for item in problems)
    assert any("dpi" in item for item in problems)
    assert any("broken vector mask" in item for item in problems)


def test_filled_gate_catches_duplicates_subjects_head_cuts_and_object_crops():
    problems = filled_problems(
        [
            {
                "slot_id": "a",
                "image_id": "photo-1",
                "requirement": "required",
                "required_objects": ["vilakku", "flowers"],
                "detected_labels": ["flowers"],
                "face_boxes": [{"x": 0, "y": 0, "w": 10, "h": 10}],
                "crop": {"x": 5, "y": 5, "w": 10, "h": 10},
            },
            {
                "slot_id": "b",
                "image_id": "photo-1",
                "whole_object": True,
                "object_box": {"x": 0, "y": 0, "w": 100, "h": 100},
                "crop": {"x": 0, "y": 0, "w": 100, "h": 100},
            },
        ]
    )
    text = " ".join(problems)
    assert "duplicate photo" in text
    assert "missing subject vilakku" in text
    assert "cuts a head" in text
    assert "crops through the object" in text


def test_designer_cannot_pass_the_admin_gate():
    with pytest.raises(HTTPException) as caught:
        assert_role(SimpleNamespace(role="DESIGNER"), "ADMIN")
    assert caught.value.status_code == 403
    user = assert_role(SimpleNamespace(role="ADMIN"), "ADMIN")
    assert user.role == "ADMIN"


def test_registration_cannot_create_an_admin():
    class Users:
        async def email_exists(self, email: str) -> bool:
            return False

        async def add(self, user) -> None:
            raise AssertionError("admin must not be stored")

    with pytest.raises(HTTPException) as caught:
        asyncio.run(
            AuthService(Users()).register(
                SimpleNamespace(email="a@example.com", password="secret", full_name="A", role="ADMIN")
            )
        )
    assert caught.value.status_code == 403


def test_real_psd_round_trip_matches_the_category_and_rejects_the_wrong_size(tmp_path: Path):
    root = atu_backend_path()
    if root is None:
        pytest.skip("template service checkout is not available")
    psd = tmp_path / "spread.psd"
    writer = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from app.template_library.psd_writer import write_spread_psd\n"
        "from app.template_library.spread_library import build_spread\n"
        "from pathlib import Path\n"
        "spread = build_spread('wedding', 'traditional', 'landscape', '15x28', 1)\n"
        "if not spread.slots:\n"
        "    sys.exit(3)\n"
        "write_spread_psd(spread, Path(sys.argv[2]))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", writer, str(root), str(psd)],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if completed.returncode == 3:
        pytest.skip("the generated template library was removed, so there is no spread to write")
    if completed.returncode != 0:
        pytest.fail(completed.stderr[-2000:])
    category = {"event": "wedding", "look": "traditional", "orientation": "landscape", "size": "15x28", "template_id": "demo"}
    blueprint = ingest_psd(psd, tmp_path / "ok", category)
    assert structural_problems(blueprint, category) == []
    assert blueprint["slots"]
    wrong = dict(category, size="12x24", orientation="landscape")
    problems = structural_problems(blueprint, wrong)
    assert any("canvas" in item for item in problems)


def _zip(members: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()
