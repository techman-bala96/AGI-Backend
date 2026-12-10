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
