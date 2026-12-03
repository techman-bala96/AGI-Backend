from app.services.drive_catalog import atu_size_is_real, drive_for_filters, norm_size


def test_placeholder_sizes_are_not_real_by_default(monkeypatch):
    monkeypatch.setattr("app.services.drive_catalog.settings.CATALOG_REAL_SIZES", "15x28")
    assert atu_size_is_real("15x28")
    assert atu_size_is_real("15×28")
    assert not atu_size_is_real("12x30")
    assert not atu_size_is_real("12x36")


def test_star_allowlist_trusts_every_atu_size(monkeypatch):
    monkeypatch.setattr("app.services.drive_catalog.settings.CATALOG_REAL_SIZES", "*")
    assert atu_size_is_real("12x36")


def test_drive_pack_is_landscape_15x28_only():
    landscape = drive_for_filters(orientation="LANDSCAPE", sheet_size=None, look="both")
    assert len(landscape) == 5
    assert {norm_size(t.sheet_size) for t in landscape} == {"15x28"}
    assert all(t.slots for t in landscape)
    assert all(t.preview_image_url for t in landscape)
    assert drive_for_filters(orientation="PORTRAIT", sheet_size=None, look="traditional") == []
    assert drive_for_filters(orientation="LANDSCAPE", sheet_size="12x30", look="both") == []
