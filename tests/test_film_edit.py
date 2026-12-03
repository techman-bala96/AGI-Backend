from app.services.film_edit import keep_ranges
from app.services.music_library import track_by_id, tracks


def test_keep_ranges_drop_dark_blurry_and_idle():
    rows = [
        {"t": 0.0, "bad": []},
        {"t": 0.4, "bad": []},
        {"t": 0.8, "bad": []},
        {"t": 1.2, "bad": ["dark"]},
        {"t": 1.6, "bad": ["blurry"]},
        {"t": 2.0, "bad": []},
        {"t": 2.4, "bad": []},
        {"t": 2.8, "bad": ["idle"]},
    ]
    kept = keep_ranges(rows, duration=3.2)
    assert kept[0] == (0.0, 1.2)
    assert (2.0, 2.8) in kept
    assert all(b - a >= 0.6 for a, b in kept)


def test_music_library_records_its_source():
    wedding = tracks("wedding")
    assert wedding and wedding[0]["id"] == "wedding-bed"
    assert "Royalty-free" in wedding[0]["license"]
    assert "compose.py" in wedding[0]["source"]
    assert track_by_id("birthday-bed")["file"].endswith("birthday.wav")
