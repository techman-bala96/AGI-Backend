"""Treatment is applied after placement, and preview uses the same renderer."""
from __future__ import annotations

import io

import numpy as np
from PIL import Image

from app.services.derivatives import ChunkedUpload, DerivativeCache, content_hash
from app.services.render_engine import apply_ops
from app.services.slot_rules import apply_overrides, file_slot_views, sentences_for
from app.services.treatment import place_with_treatment, treatment_problems, treatment_to_ops


def _image(color=(180, 40, 40)) -> Image.Image:
    return Image.new("RGB", (32, 24), color)


def test_ui_treatment_overrides_the_file_and_stays_separate_from_content():
    blueprint = {
        "canvas": {"width": 200, "height": 100},
        "slots": [
            {
                "slot_name": "lamp",
                "bbox": {"x": 0, "y": 0, "w": 80, "h": 100},
                "slot_brief": {
                    "source": "agib",
                    "required_objects": ["vilakku", "flowers"],
                    "treatment": ["grayscale"],
                },
            }
        ],
    }
    updated, missing = apply_overrides(blueprint, [{"slot_name": "lamp", "treatment": "sepia+vignette"}])
    assert missing == []
    view = file_slot_views(updated)[0]
    assert view["effective"]["subject_tags"] == ["vilakku", "flowers"]
    assert view["effective"]["treatment"] == ["sepia", "vignette"]
    assert view["field_sources"]["treatment"] == "ui"
    assert view["auto"]["treatment"] == ["grayscale"]


def test_conflicting_and_unknown_treatments_are_sentences_and_not_rendered():
    tokens = ["sepia", "black_and_white", "neon"]
    text = " ".join(treatment_problems(tokens))
    assert "conflicts" in text and "neon" in text
    ops, problems = treatment_to_ops(tokens)
    names = [op["op"] for op in ops]
    assert "tint" in names
    assert "black_and_white" not in names
    assert problems


def test_placement_stores_ops_and_does_not_change_the_source():
    source = _image()
    before = source.tobytes()
    placement = place_with_treatment({"x": 0, "y": 0, "w": 32, "h": 24}, ["sepia"], content_hash(before))
    rendered, problems = apply_ops(source, placement["ops"], target="full")
    assert source.tobytes() == before
    assert placement["original_untouched"] is True
    assert not problems
    assert rendered.getpixel((4, 4)) != source.getpixel((4, 4))


def test_preview_matches_full_render_for_sharpen_and_blur():
    source = Image.new("RGB", (1800, 900), (20, 20, 20))
    for x in range(0, 1800, 12):
        for y in range(0, 900, 12):
            source.putpixel((x, y), (240, 180, 40))
    ops = [
        {"scope": "photo", "op": "sharpen", "params": {"amount": 1.4, "radius": 2}},
        {"scope": "photo", "op": "blur", "params": {"radius": 2.5}},
        {"scope": "photo", "op": "exposure", "params": {"stops": 0.3}},
    ]
    preview, preview_problems = apply_ops(source, ops, target="preview")
    full, full_problems = apply_ops(source, ops, target="full")
    full.thumbnail(preview.size, Image.Resampling.LANCZOS)
    difference = np.abs(np.asarray(preview).astype(int) - np.asarray(full).astype(int))
    assert preview_problems == [] and full_problems == []
    assert int(difference.max()) == 0
    assert preview.size == full.size


def test_preview_and_full_color_treatment_match_after_downscale():
    source = _image()
    ops, _ = treatment_to_ops(["sepia"])
    preview, preview_problems = apply_ops(source, ops, target="preview")
    full, full_problems = apply_ops(source, ops, target="full")
    full.thumbnail(preview.size, Image.Resampling.LANCZOS)
    assert preview_problems == [] and full_problems == []
    difference = np.abs(np.asarray(preview).astype(int) - np.asarray(full).astype(int)).mean()
    assert difference < 2


def test_gate_counts_for_treatment_notes():
    views = file_slot_views(
        {
            "canvas": {"width": 100, "height": 80},
            "slots": [
                {
                    "slot_name": "a",
                    "bbox": {"x": 0, "y": 0, "w": 40, "h": 80},
                    "slot_brief": {"source": "layer_name", "treatment": ["sepia", "warm"]},
                },
                {
                    "slot_name": "b",
                    "bbox": {"x": 50, "y": 0, "w": 40, "h": 80},
                    "slot_brief": {"source": "layer_name", "treatment": ["warm", "cool"]},
                },
            ],
        }
    )
    problems = []
    for view in views:
        problems.extend(sentences_for("sheet.psd", [view], "wedding", []))
    conflict = [item for item in problems if "conflicts" in item]
    clean = [view for view in views if "conflicts" not in " ".join(sentences_for("sheet.psd", [view], "wedding", []))]
    assert len(conflict) == 1
    assert len(clean) == 1


def test_same_bytes_reuse_the_proxy_cache(tmp_path):
    cache = DerivativeCache(tmp_path)
    payload = io.BytesIO()
    _image().save(payload, "JPEG")
    raw = payload.getvalue()
    first = cache.proxy_for(raw)
    second = cache.proxy_for(raw)
    assert first[2] is False and second[2] is True
    assert first[0] == second[0]


def test_chunked_upload_rebuilds_the_original(tmp_path):
    payload = b"abc" * 1000
    uploads = ChunkedUpload(tmp_path, chunk_size=100)
    digest = content_hash(payload)
    uploads.start("up-1", len(payload), digest)
    for index in range(0, len(payload), 100):
        uploads.write_chunk("up-1", index // 100, payload[index : index + 100])
    assert uploads.complete("up-1") == payload


def test_schema_op_without_pixels_is_named():
    _image_out, problems = apply_ops(_image(), [{"scope": "slot", "op": "shadow", "params": {}}], target="full")
    assert any("does not change pixels" in item for item in problems)


def test_unknown_render_op_is_named():
    _image_out, problems = apply_ops(_image(), [{"scope": "photo", "op": "magic", "params": {}}], target="full")
    assert any("magic" in item for item in problems)
