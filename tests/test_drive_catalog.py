from app.services.drive_catalog import (
    atu_size_is_real,
    drive_detail,
    drive_for_filters,
    drive_templates,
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


def test_no_builtin_drive_templates_are_offered():
    assert drive_for_filters(orientation="LANDSCAPE", sheet_size=None, look="both") == []
    assert drive_for_filters(orientation="PORTRAIT", sheet_size=None, look="traditional") == []
    assert drive_for_filters(orientation="LANDSCAPE", sheet_size="12x30", look="both") == []
    assert drive_templates() == []
    assert drive_detail("drive:15x28-1-1") is None
