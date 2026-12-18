from app.services.fill_assign import cover_crop
from app.services.layer_info_fill import photo_series
from app.services.slot_shape import mask_from_path, slot_masks, svg_polygons


def test_svg_polygons_reads_subpaths():
    polys = svg_polygons("M0 0 L10 0 L10 10 Z M20 20 L30 20 L30 30 Z")
    assert len(polys) == 2 and polys[0][1] == (10.0, 0.0)


def test_full_box_needs_no_mask():
    assert mask_from_path("M10 10 L30 10 L30 50 L10 50 Z", {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.4}) is None


def test_notched_shape_becomes_polygon_in_slot_units():
    mask = mask_from_path("M0 0 L50 0 L50 40 L25 40 L25 20 L0 20 Z", {"x": 0, "y": 0, "w": 0.5, "h": 0.4})
    assert mask["kind"] == "polygon"
    assert [1.0, 1.0] in mask["points"] and [0.5, 0.5] in mask["points"]


def test_design_path_wins_over_psd_shape():
    bp = {"slots": [{"slot_name": "a", "bbox_norm": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}, "design_path": "M0 0 L50 0 L0 50 Z"}]}
    assert slot_masks(bp, {"a": {"path": "M0 0 L50 0 L50 50 L0 50 Z"}})["a"]["points"] == [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]


def test_cover_crop_is_the_largest_crop_and_keeps_faces():
    crop = cover_crop(1280, 720, [(600.0, 200.0, 80.0, 100.0)], 1.0)
    x, y, w, h = crop
    assert w == 720 and h == 720
    assert x <= 600 and x + w >= 680


def test_series_from_registered_people_not_names():
    assert photo_series({"bride", "groom"}, [], [], 2) == "couple"
    assert photo_series({"mother", "father"}, [], [], 5) == "family"
    assert photo_series(set(), ["Thaali"], [], 2) == "thaali"
    assert photo_series(set(), [], [], 2) == ""
