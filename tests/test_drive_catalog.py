from app.services.drive_catalog import (
    atu_size_is_real,
    drive_detail,
    drive_for_filters,
    drive_templates,
    norm_size,
)


def test_placeholder_sizes_are_not_real_by_default(monkeypatch):
    monkeypatch.setattr("app.services.drive_catalog.settings.CATALOG_REAL_SIZES", "15x28")
    assert atu_size_is_real("15x28")
    assert atu_size_is_real("15×28")
    assert not atu_size_is_real("12x30")
    assert not atu_size_is_real("12x36")


def test_star_allowlist_trusts_every_atu_size(monkeypatch):
    monkeypatch.setattr("app.services.drive_catalog.settings.CATALOG_REAL_SIZES", "*")
    assert atu_size_is_real("12x36")


def test_five_real_drive_sheets_in_one_category():
    found = drive_for_filters(
        event_type="Wedding", orientation="LANDSCAPE", sheet_size="15x28", look="both"
    )
    assert len(found) == 5
    assert {norm_size(t.sheet_size) for t in found} == {"15x28"}
    assert {t.event_type for t in found} == {"Wedding"}
    assert all(t.slots for t in found)
    assert all(t.preview_image_url for t in found)
    assert len(drive_templates()) == 5
    assert drive_detail("drive:15x28-1-5") is not None


def test_every_other_combination_returns_none():
    ok = dict(event_type="Wedding", orientation="LANDSCAPE", sheet_size="15x28", look="traditional_candid")
    assert len(drive_for_filters(**ok)) == 5
    for change in (
        {"event_type": "Birthday"},
        {"event_type": "Reception"},
        {"event_type": None},
        {"orientation": "PORTRAIT"},
        {"sheet_size": "12x30"},
        {"look": "traditional"},
        {"look": "candid"},
        {"look": None},
    ):
        assert drive_for_filters(**{**ok, **change}) == [], change


def test_every_visible_photo_area_is_a_slot_with_mask_and_design():
    from pathlib import Path

    from app.services.catalog_slots import compact_slot
    from app.services.drive_catalog import DRIVE_DIR, design_url_for

    counts = {t.style_type: len(t.slots) for t in drive_templates()}
    assert counts == {"1 (1).psd": 2, "1 (5).psd": 7, "1 (6).psd": 9, "1 (9).psd": 15, "1 (10).psd": 5}
    for t in drive_templates():
        assert t.design_image_url and t.design_image_url.endswith(".png")
        assert (DRIVE_DIR / Path(t.design_image_url).name).is_file()
        for slot in t.slots:
            assert slot.mask and slot.mask["kind"] in {"rect", "polygon"}
            assert all(0 <= u <= 1 and 0 <= v <= 1 for u, v in slot.mask["points"])
            assert 0 <= slot.x_pct and slot.x_pct + slot.width_pct <= 100.1
        detail = drive_detail(t.id)
        assert [s["mask"] for s in detail["slots"]] == [s.mask for s in t.slots]
        assert detail["design_url"] == t.design_image_url
    # ATU slots keep their mask through the Gambits card payload.
    atu_slot = {"slot_name": "photo-01", "bbox_norm": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
                "mask": {"kind": "polygon", "points": [[0, 0], [1, 0], [1, 1], [0, 0.5]]}}
    assert compact_slot(atu_slot, 8400, 4500, 0)["mask"]["kind"] == "polygon"
    assert design_url_for({"library_key": "drive/15x28-1_9"}).endswith("design-15x28-1_9.png")
    assert design_url_for({"folder_path": "fixtures/real_psd_pack/15x28-1_10"}).endswith("design-15x28-1_10.png")
    assert design_url_for({"id": "something-else"}) is None


def test_cards_have_a_proper_title_in_sheet_order():
    assert [t.title for t in drive_templates()] == [f"Wedding 15×28 · Sheet {i}" for i in range(1, 6)]


def test_sheets_carry_sample_preview_and_slot_samples():
    from app.services.drive_catalog import drive_templates

    sheets = drive_templates()
    assert all(t.sample_preview_url and t.sample_preview_url.endswith(".jpg") for t in sheets)
    for t in sheets:
        photos = [s.sample["photo"] for s in t.slots if s.sample]
        assert len(photos) == len(t.slots)  # every photo area is filled in the preview
        assert len(set(photos)) == len(photos)  # no photo twice on a sheet
    assert [t.overlay_image_url is not None for t in sheets] == [False, True, False, False, False]
