"""End-to-end product checks that do not need a running database.

Each function is one scenario. It returns a short note, or raises when the product is wrong.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi import HTTPException
from PIL import Image

from app.services.admin_quality_gate import filled_problems
from app.services.derivatives import make_proxy, open_rgb
from app.services.event_video import render_event_film
from app.services.print_pdf import write_print_pdf
from app.services.render_engine import apply_ops
from app.services.scene_match import has_defect
from app.services.shot_taxonomy import assignment_problems
from app.services.slot_rules import parse_rules_import, rules_to_csv
from app.services.template_set_service import choose_template_source, psd_members, publish_block_reason
from app.services.treatment import place_with_treatment, treatment_to_ops

ROOT = Path(__file__).resolve().parents[1]
ATU = Path("/agent/repos/ATU-Backend")
RAW = Path(__file__).resolve().parent / "fixtures" / "sample.dng"


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def admin_upload_valid() -> str:
    members = psd_members([("hero.psd", b"8BPS-demo")])
    assert members == [("hero.psd", b"8BPS-demo")]
    return "one PSD accepted"


def admin_upload_invalid() -> str:
    try:
        psd_members([("photo.jpg", b"jpeg")])
    except HTTPException as exc:
        assert exc.status_code == 400
        return "jpeg rejected"
    raise AssertionError("a jpeg was accepted as a template")


def admin_upload_zip() -> str:
    archive = _zip({"a.psd": b"one", "notes.txt": b"skip", "nested/b.psd": b"two"})
    names = [name for name, _payload in psd_members([("pack.zip", archive)])]
    assert names == ["a.psd", "b.psd"]
    return "zip expanded to two PSDs, notes skipped"


def admin_upload_duplicate() -> str:
    same = psd_members([("hero.psd", b"same"), ("hero.psd", b"same")])
    assert same == [("hero.psd", b"same")]
    try:
        psd_members([("hero.psd", b"one"), ("hero.psd", b"two")])
    except HTTPException as exc:
        assert exc.status_code == 409
        return "identical duplicate kept once; conflicting duplicate rejected"
    raise AssertionError("two different files with the same name were both kept")


def slot_rules_json_csv() -> str:
    document = [
        {
            "file_id": 1,
            "filename": "sheet.psd",
            "slots": [
                {
                    "slot_name": "cake",
                    "effective": {
                        "roles": ["birthday_person"],
                        "optional_roles": ["mother", "father"],
                        "requirement": "required",
                        "subject_tags": ["cake"],
                        "shot_type": "cake_cutting",
                        "treatment": ["warm"],
                    },
                }
            ],
        }
    ]
    # The CSV writer reads every override key. Fill the ones this row does not set.
    from app.services.slot_rules import _OVERRIDE_KEYS

    for key in _OVERRIDE_KEYS:
        document[0]["slots"][0]["effective"].setdefault(key, [])
    csv_text = rules_to_csv(document)
    rows, _extra = parse_rules_import(csv_text.encode(), "text/csv")
    assert rows[0]["shot_type"] == "cake_cutting"
    assert "birthday_person" in rows[0]["roles"]
    payload = json.dumps({"slots": [{"slot_name": "cake", "shot_type": "cake_cutting", "roles": "birthday_person"}]}).encode()
    json_rows, _extra = parse_rules_import(payload, "application/json")
    assert json_rows[0]["slot_name"] == "cake"
    return "CSV and JSON round-trip kept the cake slot"


def publish_unpublish_fallback() -> str:
    assert publish_block_reason([]) is not None
    assert publish_block_reason(["rejected"]) is not None
    assert publish_block_reason(["accepted", "rejected"]) is not None
    assert publish_block_reason(["accepted"]) is None
    source, rows = choose_template_source([], [{"id": "atu:1"}])
    assert source == "builtin" and rows == [{"id": "atu:1"}]
    source, rows = choose_template_source([{"id": "set:9"}], [{"id": "atu:1"}])
    assert source == "admin"
    return "publish blocked unless every file is accepted; unpublished category falls back to the built-in library"


def album_build_every_cell() -> str:
    if not ATU.exists():
        raise AssertionError("ATU-Backend checkout is missing, so the built-in catalog cannot be built")
    script = (
        "import json\n"
        "from app.template_library.premium_catalog import cell_gate_rows, gate_catalog\n"
        "rows = cell_gate_rows()\n"
        "print(json.dumps({'rows': rows, 'gate': gate_catalog()}))\n"
    )
    completed = subprocess.run([sys.executable, "-c", script], cwd=str(ATU), capture_output=True, text=True, timeout=180)
    if completed.returncode != 0:
        raise AssertionError(completed.stderr[-2000:])
    payload = json.loads(completed.stdout)
    rows = payload["rows"]
    gate = payload["gate"]
    assert len(rows) == 13 * 3 * 2 * 4
    assert all(row["spreads"] == 50 and row["duplicate_geometry"] == 0 and row["unique_geometries"] == 50 for row in rows)
    assert gate["cells"] == 312
    assert gate["duplicate_geometry"] == 0
    assert gate["cross_event_worst_overlap"] < 0.2
    assert gate["shot_mismatch_placed"] == 0
    assert gate["missing_required_person_placed"] == 0
    assert gate["print_ready"] == 0
    report = ATU / "fixtures" / "spread_library" / "reports" / "catalog-cells.tsv"
    report.parent.mkdir(parents=True, exist_ok=True)
    header = list(rows[0].keys())
    lines = ["\t".join(header)]
    lines.extend("\t".join(str(row[key]) for key in header) for row in rows)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (
        f"312 cells x 50 spreads; unfilled slots {gate['slots_unfilled']}; "
        f"print_ready {gate['print_ready']}; worst cross-event overlap {gate['cross_event_worst_overlap']}"
    )


def shot_type_mismatch() -> str:
    problems = assignment_problems(
        wanted_shot="cake_cutting",
        predicted_shot="portrait",
        required_roles=["birthday_person"],
        present_roles=["birthday_person"],
    )
    assert any("Shot type mismatch" in item for item in problems)
    return problems[0]


def required_person_mismatch() -> str:
    problems = assignment_problems(
        wanted_shot="cake_cutting",
        predicted_shot="cake_cutting",
        required_roles=["birthday_person"],
        present_roles=["mother"],
    )
    assert any("Missing required person" in item for item in problems)
    clean = assignment_problems(
        wanted_shot="cake_cutting",
        predicted_shot="cake_cutting",
        required_roles=["birthday_person"],
        present_roles=["birthday_person", "mother"],
    )
    assert clean == []
    return "cake slot rejects a mother-only photo and accepts the birthday person"


def duplicate_photo() -> str:
    problems = filled_problems(
        [
            {"slot_id": "left", "image_id": "same.jpg"},
            {"slot_id": "right", "image_id": "same.jpg"},
        ]
    )
    assert any("duplicate photo" in item for item in problems)
    return "same image id on two slots is flagged"


def blurry_photo() -> str:
    photo = SimpleNamespace(cull_status=None, quality_score=0.9, technical_metadata={"sharpness": 10}, faces=[])
    assert has_defect(photo) is True
    sharp = SimpleNamespace(cull_status=None, quality_score=0.9, technical_metadata={"sharpness": 80}, faces=[])
    assert has_defect(sharp) is False
    return "sharpness below 40 is flagged; a sharp photo is kept"


def blink_photo() -> str:
    face = SimpleNamespace(eye_open_score=0.05)
    photo = SimpleNamespace(cull_status=None, quality_score=0.9, technical_metadata={"sharpness": 90}, faces=[face])
    assert has_defect(photo) is True
    return "closed eyes are flagged"


def huge_image_proxy() -> str:
    image = Image.new("RGB", (4800, 3200), (20, 40, 80))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    proxy = make_proxy(buffer.getvalue())
    opened = Image.open(io.BytesIO(proxy))
    assert max(opened.size) <= 1600
    return f"4800x3200 proxy is {opened.size[0]}x{opened.size[1]}"


def raw_decode() -> str:
    if not RAW.exists():
        raise AssertionError("sample.dng is missing")
    rgb = open_rgb(RAW.read_bytes())
    assert rgb.size[0] > 0 and rgb.size[1] > 0
    proxy = make_proxy(RAW.read_bytes(), long_side=16)
    assert max(Image.open(io.BytesIO(proxy)).size) <= 16
    return f"RAW decoded to {rgb.size[0]}x{rgb.size[1]}"


def treatment_applied() -> str:
    source = Image.new("RGB", (40, 30), (180, 40, 40))
    before = source.tobytes()
    placement = place_with_treatment({"x": 0, "y": 0, "w": 40, "h": 30}, ["sepia"], "hash")
    rendered, problems = apply_ops(source, placement["ops"], target="full")
    assert not problems
    assert source.tobytes() == before
    assert rendered.getpixel((4, 4)) != source.getpixel((4, 4))
    return "sepia changed the placed pixels and left the file untouched"


def preview_final_parity() -> str:
    source = Image.new("RGB", (80, 60), (30, 90, 160))
    ops, problems = treatment_to_ops(["warm", "vignette"])
    assert not problems
    preview, _ = apply_ops(source, ops, target="preview")
    full, _ = apply_ops(source, ops, target="full")
    full.thumbnail(preview.size, Image.Resampling.LANCZOS)
    difference = float(np.abs(np.asarray(preview).astype(int) - np.asarray(full).astype(int)).mean())
    if difference >= 2:
        raise AssertionError(f"preview and final differ by {difference:.3f}")
    return f"mean absolute difference {difference:.3f}"


def export_pdf() -> str:
    page = Image.new("RGB", (320, 180), (244, 232, 214))
    path = ROOT / "storage" / "e2e" / "spread.pdf"
    write_print_pdf([page], path)
    header = path.read_bytes()[:5]
    assert header == b"%PDF-"
    return f"wrote {path.name} ({path.stat().st_size} bytes). Preview page, not a 300 dpi master"


def event_video_from_footage() -> str:
    still = Path("/agent/repos/ATU-Backend/fixtures/spread_library/sample_images/gen-bt-04-friends.jpg")
    if not still.exists():
        raise AssertionError("a birthday friends photograph is missing, so the sample film cannot be built")
    folder = ROOT / "storage" / "e2e"
    folder.mkdir(parents=True, exist_ok=True)
    dark = folder / "dark.mp4"
    good = folder / "good.mp4"
    footage = folder / "raw-footage.mp4"
    fill = "scale=640:360:force_original_aspect_ratio=increase,crop=640:360"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=1.5", "-pix_fmt", "yuv420p", str(dark)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", str(still), "-vf", fill, "-t", "2.5", "-pix_fmt", "yuv420p", str(good)], check=True, capture_output=True)
    listing = folder / "list.txt"
    listing.write_text(f"file '{dark}'\nfile '{good}'\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(footage)], check=True, capture_output=True)
    result = render_event_film(footage, folder / "event.mp4", event="birthday", people="Asha and her family", venue="The garden house", date="12 March 2026")
    assert result["bytes"] > 0
    assert "dark" in result["removed_reasons"]
    assert result["kept"]
    assert {item["moment"] for item in result["kept"]} <= {"cake_cutting", "group_photo", "candid"}
    return f"highlight {result['duration']:.1f}s, removed {', '.join(result['removed_reasons'])}, kept {len(result['kept'])} moments"


def http_api_postgres() -> str:
    import socket

    for port in (5433, 5432):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return f"postgres is listening on {port}"
        except OSError:
            continue
    raise RuntimeError(
        "Postgres is not running in this environment, so the HTTP admin upload, publish, and album API were not exercised. "
        "The same rules are covered by the service checks above."
    )


SCENARIOS = [
    ("admin_upload_valid", admin_upload_valid),
    ("admin_upload_invalid", admin_upload_invalid),
    ("admin_upload_zip", admin_upload_zip),
    ("admin_upload_duplicate", admin_upload_duplicate),
    ("slot_rules_json_csv", slot_rules_json_csv),
    ("publish_unpublish_fallback", publish_unpublish_fallback),
    ("album_build_every_cell", album_build_every_cell),
    ("shot_type_mismatch", shot_type_mismatch),
    ("required_person_mismatch", required_person_mismatch),
    ("duplicate_photo", duplicate_photo),
    ("blurry_photo", blurry_photo),
    ("blink_photo", blink_photo),
    ("huge_image_proxy", huge_image_proxy),
    ("raw_decode", raw_decode),
    ("treatment_applied", treatment_applied),
    ("preview_final_parity", preview_final_parity),
    ("export_pdf", export_pdf),
    ("event_video_from_footage", event_video_from_footage),
    ("http_api_postgres", http_api_postgres),
]
