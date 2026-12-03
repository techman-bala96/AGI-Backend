"""Look labels coming back from the spread library."""
from app.services.album_crud_service import _derive_style_family, _matches_style_family


def test_traditional_plus_candid_is_its_own_look():
    label = "Traditional + Candid · Wedding spread 01"
    assert _derive_style_family(label) == "traditional_candid"
    assert _matches_style_family(label, "both")
    assert _matches_style_family(label, "traditional_candid")
    assert not _matches_style_family(label, "candid")
    assert not _matches_style_family(label, "traditional")


def test_single_looks_stay_distinct():
    assert _derive_style_family("Candid · Birthday spread 02") == "candid"
    assert _derive_style_family("Traditional · Wedding spread 01") == "traditional"
    assert _matches_style_family("Candid · Birthday spread 02", "candy")
