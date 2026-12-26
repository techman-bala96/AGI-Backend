"""Scenario tests for global auto-fill. No photo is reused."""
import io

from PIL import Image, ImageDraw, ImageFilter

from app.services.fill_assign import PhotoIn, SlotIn, assign, crop_containing, guard_swap
from app.services.photo_assess import assess_bytes, dhash, group_duplicates, hamming, judge


def _p(pid, people, **kw):
    base = dict(width=2000, height=2000, quality=0.8, face_boxes=[(800, 400, 400, 400)], shot_type="portrait")
    base.update(kw)
    return PhotoIn(id=pid, people=set(people), **base)


def _s(sid, required, **kw):
    names = kw.pop("names", {r: r.replace("_", " ").title() for r in required})
    return SlotIn(id=sid, required=set(required), names=names, **kw)


def by_id(rows):
    return {row.slot_id: row for row in rows}


def test_exact_match_beats_a_larger_group():
    slots = [_s("couple", ["bride", "groom"], min_count=2, max_count=2, aspect=1)]
    photos = [
        _p("group", ["bride", "groom", "groom_father"], quality=0.95, unregistered_faces=0, face_boxes=[(100, 100, 200, 200)] * 3),
        _p("exact", ["bride", "groom"], quality=0.7, face_boxes=[(700, 300, 300, 300), (1100, 300, 300, 300)]),
    ]
    got = by_id(assign(slots, photos))["couple"]
    assert got.photo_id == "exact"
    assert got.match == "exact"
    assert got.missing == []


def test_partial_when_mother_is_missing_and_photo_is_not_reused():
    names = {"bride": "Bride", "groom": "Groom", "groom_father": "Groom's Father", "groom_mother": "Groom's Mother"}
    slots = [
        _s("parents", ["groom_father", "groom_mother"], names=names, min_count=2, max_count=2, aspect=1.2),
    ]
    photos = [
        _p("trio", ["bride", "groom", "groom_father"], face_boxes=[(400, 200, 250, 250)] * 3),
    ]
    got = by_id(assign(slots, photos))["parents"]
    assert got.photo_id == "trio"
    assert got.match == "partial"
    assert "Groom's Mother" in got.missing
    assert "Partial match" in got.warning


def test_required_person_has_zero_photos():
    slots = [_s("only", ["bride"], min_count=1, max_count=1, aspect=1)]
    photos = [_p("groom", ["groom"])]
    got = by_id(assign(slots, photos))["only"]
    assert got.photo_id is None
    assert "Bride" in got.warning
    assert got.match == "empty"


def test_portrait_slot_rejects_a_group_photo():
    slots = [_s("port", ["bride"], min_count=1, max_count=1, aspect=0.75, shot_type="portrait")]
    group = _p(
        "group",
        ["bride", "groom"],
        width=1600,
        height=1000,
        face_boxes=[(200, 200, 280, 280), (900, 180, 300, 300)],
        shot_type="couple",
    )
    portrait = _p("solo", ["bride"], width=900, height=1400, face_boxes=[(250, 180, 320, 400)])
    got = by_id(assign(slots, [group, portrait]))["port"]
    assert got.photo_id == "solo"


def test_vertical_portrait_is_rejected_for_a_horizontal_slot():
    slots = [_s("wide", ["bride", "groom"], min_count=2, max_count=2, aspect=2.4, shot_type="couple")]
    vertical = _p("tall", ["bride", "groom"], width=800, height=1400, face_boxes=[(200, 200, 180, 200), (200, 700, 180, 200)])
    wide = _p("wide", ["bride", "groom"], width=1800, height=1100, face_boxes=[(300, 250, 280, 320), (1000, 240, 280, 320)])
    got = by_id(assign(slots, [vertical, wide]))["wide"]
    assert got.photo_id == "wide"


def test_groom_is_not_placed_in_his_mothers_hole():
    names = {"groom": "Karthik, Groom", "groom_mother": "Lakshmi, Groom's mother"}
    slots = [
        _s("portrait", ["groom"], names=names, min_count=1, max_count=1, aspect=1, order=1),
        _s("mother", ["groom_mother"], names=names, min_count=1, max_count=1, aspect=1, order=0),
    ]
    photos = [_p("groom", ["groom"])]
    got = by_id(assign(slots, photos))
    assert got["portrait"].photo_id == "groom"
    assert got["portrait"].match == "exact"
    assert got["mother"].photo_id is None
    assert "Lakshmi" in got["mother"].warning


def test_partial_only_when_the_leftover_covers_someone_required():
    names = {"groom_father": "Raman, Groom's father", "groom_mother": "Lakshmi, Groom's mother"}
    slots = [_s("parents", ["groom_father", "groom_mother"], names=names, min_count=1, max_count=2, aspect=1.2)]
    photos = [_p("dad", ["groom_father"])]
    got = by_id(assign(slots, photos))["parents"]
    assert got.photo_id == "dad"
    assert got.match == "partial"
    assert "Lakshmi" in got.missing[0] or "Lakshmi" in got.warning


def test_exact_role_holes_are_filled_before_a_shared_group():
    slots = [
        _s("couple", ["bride", "groom"], min_count=2, max_count=2, aspect=1.4, order=0),
        _s("bride", ["bride"], min_count=1, max_count=1, aspect=0.8, order=1),
        _s("groom", ["groom"], min_count=1, max_count=1, aspect=0.8, order=2),
    ]
    photos = [
        _p("pair", ["bride", "groom"], face_boxes=[(400, 300, 280, 280), (900, 300, 280, 280)]),
        _p("her", ["bride"]),
        _p("him", ["groom"]),
    ]
    got = by_id(assign(slots, photos))
    assert got["couple"].photo_id == "pair"
    assert got["bride"].photo_id == "her"
    assert got["groom"].photo_id == "him"


def test_person_only_in_a_group_shot():
    slots = [_s("dad", ["groom_father"], names={"groom_father": "Groom's Father"}, min_count=1, max_count=4, aspect=1.4)]
    photos = [_p("group", ["groom_father", "groom", "bride"], shot_type="group", face_boxes=[(200, 200, 200, 200)] * 3)]
    got = by_id(assign(slots, photos))["dad"]
    assert got.photo_id == "group"


def test_similar_siblings_are_not_an_exact_match():
    slots = [_s("sis", ["sister_a"], names={"sister_a": "Older sister"}, min_count=1, max_count=1, aspect=1)]
    photos = [_p("twin", ["sister_a"], ambiguous={"sister_a", "sister_b"})]
    got = by_id(assign(slots, photos))["sis"]
    assert got.match == "partial"
    assert "similar" in got.warning.lower()


def test_unregistered_face_dominates():
    slots = [_s("bride", ["bride"], min_count=1, max_count=1, aspect=1)]
    photos = [
        _p("crowd", ["bride"], unregistered_faces=4, quality=0.9, face_boxes=[(100, 100, 80, 80)] * 5),
        _p("solo", ["bride"], quality=0.6),
    ]
    assert by_id(assign(slots, photos))["bride"].photo_id == "solo"


def test_registry_change_reassigns():
    slots = [_s("a", ["bride"], min_count=1, max_count=1, aspect=1)]
    before = _p("pic", [])
    first = by_id(assign(slots, [before]))["a"]
    assert first.photo_id is None
    assert first.match == "empty"
    after = _p("pic", ["bride"])
    second = by_id(assign(slots, [after]))["a"]
    assert second.match == "exact"


def test_minmax_conflicts_with_required_people():
    slots = [_s("tight", ["bride", "groom", "groom_father"], min_count=1, max_count=2, aspect=1)]
    photos = [_p("all3", ["bride", "groom", "groom_father"], face_boxes=[(300, 200, 200, 200)] * 3)]
    got = by_id(assign(slots, photos))["tight"]
    assert "at most 2" in got.warning
    assert got.photo_id == "all3"


def test_fewer_photos_than_slots_never_repeats():
    slots = [
        _s("a", ["bride"], order=0, aspect=1),
        _s("b", ["groom"], order=1, aspect=1),
        _s("c", ["groom_father"], names={"groom_father": "Groom's Father"}, order=2, aspect=1),
    ]
    photos = [_p("only", ["bride"])]
    rows = assign(slots, photos)
    used = [r.photo_id for r in rows if r.photo_id]
    assert used == ["only"]
    assert sum(1 for r in rows if r.photo_id is None) == 2
    assert any("smaller template" in r.warning for r in rows)


def test_many_photos_picks_the_best_exact():
    slots = [_s("b", ["bride"], min_count=1, max_count=1, aspect=1)]
    photos = [_p("soft", ["bride"], quality=0.2), _p("sharp", ["bride"], quality=0.95)]
    assert by_id(assign(slots, photos))["b"].photo_id == "sharp"


def test_culled_duplicates_are_not_reused():
    slots = [_s("a", ["bride"], order=0, aspect=1), _s("b", ["bride"], order=1, aspect=1)]
    photos = [_p("keep", ["bride"], quality=0.9), _p("dup", ["bride"], quality=0.4, culled=True)]
    rows = assign(slots, photos)
    assert [r.photo_id for r in rows].count("keep") == 1
    assert all(r.photo_id != "dup" for r in rows)


def test_blurry_and_closed_eye_are_rejected_by_judge():
    blur = judge({"sharpness": 5, "exposure": 120, "eye_open": 0.9, "face_count": 1})
    shut = judge({"sharpness": 200, "exposure": 120, "eye_open": 0.05, "face_count": 1})
    assert blur["reject"] and "Blurry" in blur["reasons"]
    assert shut["reject"] and any("Eyes" in r for r in shut["reasons"])


def test_mixed_orientations_still_fit_when_the_head_has_room():
    wide = _p("wide", ["bride"], width=3000, height=1200, face_boxes=[(1300, 200, 300, 300)])
    tall = _p("tall", ["groom"], width=1200, height=3000, face_boxes=[(400, 400, 350, 350)])
    slots = [_s("w", ["bride"], aspect=2.2, order=0), _s("t", ["groom"], aspect=0.5, order=1)]
    got = by_id(assign(slots, [wide, tall]))
    assert got["w"].photo_id == "wide"
    assert got["t"].photo_id == "tall"


def test_low_resolution_warns_but_can_still_fill():
    slots = [_s("a", ["bride"], aspect=1)]
    photos = [_p("small", ["bride"], low_res=True, quality=0.7)]
    got = by_id(assign(slots, photos))["a"]
    assert got.photo_id == "small"
    assert "300 dpi" in got.warning


def test_corrupt_and_wrong_event_and_tiny_faces():
    slots = [_s("a", ["bride"], aspect=1), _s("b", ["groom"], aspect=1, order=1)]
    photos = [
        _p("bad", ["bride"], corrupt=True),
        _p("other", ["bride"], event_ok=False, quality=0.4),
        _p("tiny", ["groom"], face_too_small=True, quality=0.5),
        _p("good", ["bride"], quality=0.9),
    ]
    got = by_id(assign(slots, photos))
    assert got["a"].photo_id == "good"
    assert got["b"].photo_id == "tiny"
    assert "too small" in got["b"].warning


def test_person_at_the_frame_edge_cannot_fill_a_wide_hole():
    # The person already fills the short side, so a tall hole would cut the head.
    edge = _p("edge", ["bride"], width=900, height=420, face_boxes=[(20, 0, 860, 180)])
    safe = _p("safe", ["bride"], width=2000, height=2000, face_boxes=[(800, 600, 300, 300)])
    slots = [_s("tall", ["bride"], aspect=0.45)]
    got = by_id(assign(slots, [edge, safe]))["tall"]
    assert got.photo_id == "safe"


def test_group_that_cannot_fit_the_aspect_is_skipped():
    # Three faces span the whole frame; a very tall slot cannot contain them.
    faces = [(10, 10, 200, 200), (300, 10, 200, 200), (590, 10, 200, 200)]
    group = _p("group", ["bride", "groom", "groom_father"], width=800, height=300, face_boxes=faces, shot_type="group")
    other = _p("solo", ["bride"], width=1000, height=1600, face_boxes=[(300, 200, 300, 300)])
    slots = [
        _s("tall", ["bride", "groom", "groom_father"], aspect=0.12, max_count=3, min_count=3, order=0),
        _s("port", ["bride"], aspect=0.7, order=1),
    ]
    got = by_id(assign(slots, [group, other]))
    assert got["port"].photo_id == "solo"
    assert got["tall"].photo_id != "group"


def test_adjacent_slots_avoid_the_same_shot_type():
    slots = [
        _s("left", ["bride"], aspect=1, order=0),
        _s("right", ["groom"], aspect=1, order=1, avoid_shot="portrait"),
    ]
    photos = [
        _p("gp", ["groom"], shot_type="portrait", quality=0.7),
        _p("gg", ["groom"], shot_type="group", quality=0.68, face_boxes=[(400, 300, 250, 250), (900, 300, 250, 250)]),
        _p("bp", ["bride"], shot_type="portrait", quality=0.8),
    ]
    got = by_id(assign(slots, photos))
    assert got["right"].photo_id == "gg"
    assert got["left"].photo_id == "bp"


def test_look_mismatch_is_penalized():
    slots = [_s("trad", ["bride"], look="traditional", aspect=1)]
    photos = [
        _p("cand", ["bride"], look="candid", quality=0.9),
        _p("trad", ["bride"], look="traditional", quality=0.7),
    ]
    assert by_id(assign(slots, photos))["trad"].photo_id == "trad"


def test_optional_hole_stays_empty_when_nothing_is_good():
    slots = [_s("opt", ["bride"], optional=True, aspect=1)]
    photos = [_p("stranger", ["guest"], quality=0.4)]
    got = by_id(assign(slots, photos))["opt"]
    assert got.photo_id is None
    assert got.match == "hidden"
    assert "optional" in got.warning.lower() or "Hide" in got.warning


def test_global_assignment_does_not_starve_the_only_groom_photo():
    slots = [
        _s("bride", ["bride"], order=0, aspect=1, min_count=1, max_count=2),
        _s("groom", ["groom"], order=1, aspect=1, min_count=1, max_count=2),
    ]
    photos = [
        _p("couple", ["bride", "groom"], quality=0.99, face_boxes=[(500, 400, 300, 300), (1000, 400, 300, 300)]),
        _p("solo", ["bride"], quality=0.8),
    ]
    got = by_id(assign(slots, photos))
    assert got["groom"].photo_id == "couple"
    assert got["bride"].photo_id == "solo"
    assert len({got["groom"].photo_id, got["bride"].photo_id}) == 2


def test_no_photo_is_ever_reused_across_many_slots():
    slots = [_s(f"s{i}", ["bride"], order=i, aspect=1, max_count=2) for i in range(6)]
    photos = [_p(f"p{i}", ["bride"], quality=0.5 + i / 20) for i in range(4)]
    rows = assign(slots, photos)
    used = [r.photo_id for r in rows if r.photo_id]
    assert len(used) == len(set(used)) == 4


def test_manual_swap_blocks_a_duplicate_until_exchange_is_requested():
    current = {"a": "p1", "b": "p2"}
    assert guard_swap(current, "a", "p2", allow_swap=False) == ("block", "b")
    assert guard_swap(current, "a", "p2", allow_swap=True) == ("swap", "b")
    assert guard_swap(current, "a", "p3", allow_swap=False) == ("ok", None)


def test_deleting_a_placed_photo_refills_from_what_is_left():
    slots = [_s("a", ["bride"], order=0, aspect=1), _s("b", ["groom"], order=1, aspect=1)]
    photos = [_p("b1", ["bride"]), _p("g1", ["groom"]), _p("b2", ["bride"], quality=0.4)]
    first = by_id(assign(slots, photos))
    # The bride hole keeps its photo; the freed hole is filled by running again
    # with the deleted photo culled and the surviving assignment locked out.
    remaining = [p for p in photos if p.id != first["a"].photo_id]
    locked = {first["b"].photo_id}
    refill_pool = [p for p in remaining if p.id not in locked]
    again = by_id(assign([slots[0]], refill_pool))
    assert again["a"].photo_id == "b2"
    assert again["a"].photo_id != first["b"].photo_id


def test_edge_crop_returns_none_when_heads_would_be_cut():
    assert crop_containing(400, 400, (0, 0, 390, 390), 0.25) is None
    crop = crop_containing(2000, 2000, (800, 700, 300, 500), 1.0)
    assert crop is not None
    x, y, w, h = crop
    assert x <= 800 and y <= 700 and x + w >= 1100 and y + h >= 1200


def test_upload_hashes_group_exact_and_near_duplicates():
    def jpeg(color, noise=0):
        im = Image.new("RGB", (64, 64), color)
        if noise:
            d = ImageDraw.Draw(im)
            d.point((noise, noise), fill=(noise, 0, 0))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=90)
        return buf.getvalue()

    a = jpeg((180, 40, 40))
    b = jpeg((180, 40, 40), noise=3)
    assert hamming(dhash(Image.open(io.BytesIO(a))), dhash(Image.open(io.BytesIO(b)))) <= 8
    rows = [
        {"id": "a", "phash": f"{dhash(Image.open(io.BytesIO(a))):016x}", "quality": 0.9, "reject": False, "reasons": []},
        {"id": "b", "phash": f"{dhash(Image.open(io.BytesIO(b))):016x}", "quality": 0.4, "reject": False, "reasons": []},
    ]
    group_duplicates(rows)
    assert rows[0]["cull"] == "active"
    assert rows[1]["cull"] == "culled"


def test_corrupt_heic_raw_and_exif_orientation():
    corrupt = assess_bytes(b"not-a-photo", filename="x.jpg")
    assert corrupt["reject"]
    heic = assess_bytes(b"not really", filename="IMG_1.HEIC")
    assert any("HEIC" in r or "RAW" in r for r in heic["reasons"])
    raw = assess_bytes(b"II*\x00fake", filename="DSC.CR2")
    assert raw["reject"] or any("RAW" in r or "HEIC" in r for r in raw["reasons"])
    im = Image.new("RGB", (30, 80), (240, 220, 200))
    buf = io.BytesIO()
    im.save(buf, format="JPEG")
    turned = assess_bytes(buf.getvalue(), filename="up.jpg")
    assert turned["width"] == 30 and turned["height"] == 80


def test_reupload_of_the_same_file_is_a_duplicate():
    im = Image.new("RGB", (40, 40), (10, 80, 90))
    buf = io.BytesIO()
    im.save(buf, format="JPEG")
    data = buf.getvalue()
    first = assess_bytes(data, filename="a.jpg")
    second = assess_bytes(data, filename="a-again.jpg")
    rows = [
        {"id": "1", "phash": first["phash"], "quality": first["quality"], "reject": False, "reasons": []},
        {"id": "2", "phash": second["phash"], "quality": second["quality"], "reject": False, "reasons": []},
    ]
    group_duplicates(rows, max_distance=0)
    assert rows[1]["cull"] == "culled"


def test_huge_batch_assigns_without_reuse():
    slots = [_s(f"s{i}", [f"p{i}"], order=i, aspect=1, names={f"p{i}": f"Person {i}"}) for i in range(30)]
    photos = [_p(f"ph{i}", [f"p{i}"], quality=0.5) for i in range(80)]
    rows = assign(slots, photos)
    used = [r.photo_id for r in rows if r.photo_id]
    assert len(used) == 30
    assert len(set(used)) == 30


def test_sharp_photo_is_not_rejected():
    im = Image.new("RGB", (200, 200), (250, 240, 230))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 20, 180, 180), outline=(20, 20, 20), width=4)
    d.ellipse((70, 60, 130, 130), outline=(10, 10, 10), width=3)
    blur = im.filter(ImageFilter.GaussianBlur(12))
    sharp = assess_bytes(_jpeg(im), filename="sharp.jpg")
    soft = assess_bytes(_jpeg(blur), filename="soft.jpg")
    assert soft["sharpness"] < sharp["sharpness"]


def _jpeg(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_least_bad_crop_keeps_heads_in_a_wide_strip():
    from app.services.fill_assign import least_bad_crop

    faces = [(500.0, 200.0, 120.0, 150.0), (700.0, 210.0, 110.0, 140.0)]
    x, y, w, h = least_bad_crop(1280, 720, faces, 5.4)
    assert abs(w / h - 5.4) < 0.01 and w <= 1280 and h <= 720
    # the top of the highest head (with a little headroom) is inside the strip
    assert y <= 200 - 0.3 * 150 and y + h >= 200 + 0.5 * 150


def test_least_bad_crop_without_faces_is_centred_cover():
    from app.services.fill_assign import least_bad_crop

    x, y, w, h = least_bad_crop(1000, 1000, [], 2.0)
    assert (round(x), round(y), round(w), round(h)) == (0, 250, 1000, 500)


def test_one_sheet_never_shows_the_same_picture_twice():
    from app.services.fill_assign import PhotoIn, SlotIn, assign

    slots = [SlotIn(id=f"s{i}", aspect=1.5, sheet="A" if i < 2 else "B", allow_uncovered=True) for i in range(4)]
    photos = [
        PhotoIn(id="p1", width=1500, height=1000, group="g1"),
        PhotoIn(id="p1b", width=1500, height=1000, group="g1", spare=True),
        PhotoIn(id="p2", width=1500, height=1000, group="g2"),
        PhotoIn(id="p2b", width=1500, height=1000, group="g2", spare=True),
    ]
    placed = {p.slot_id: p.photo_id for p in assign(slots, photos)}
    group = {p.id: p.group for p in photos}
    for sheet in ("A", "B"):
        ids = [placed[s.id] for s in slots if s.sheet == sheet and placed.get(s.id)]
        assert len({group[i] for i in ids}) == len(ids)


def test_crop_slides_a_head_out_from_under_a_photo_above():
    from app.services.fill_assign import crop_zoom, fill_crop

    # Tall slot whose top-left corner is covered by another photo; the portrait's hair
    # touches the photo's own top edge. The crop should stay loose, not zoom on the face.
    mask = {"points": [[0.4, 0.0], [0.4, 0.3], [0.0, 0.3], [0.0, 1.0], [0.96, 1.0], [0.96, 0.0]]}
    faces = [(338.0, 89.0, 111.0, 139.0)]
    aspect = 0.647
    crop = fill_crop(864, 1152, faces, aspect, mask)
    assert crop_zoom(864, 1152, crop, aspect) > 0.9


def test_dynamic_scene_analysis_distinguishes_building_mandap_fire_closeup_walking():
    from PIL import Image, ImageDraw
    from app.services.photo_assess import analyze_scene

    # 1. Architectural building (strong horizontal/vertical lines, 0 faces) -> venue/building
    bldg = Image.new("RGB", (640, 360), (220, 225, 230))
    d = ImageDraw.Draw(bldg)
    for x in range(40, 620, 60):
        d.rectangle([x, 60, x + 20, 340], fill=(40, 40, 45))
    for y in range(60, 340, 50):
        d.line([(20, y), (620, y)], fill=(30, 30, 35), width=4)
    res_bldg = analyze_scene(bldg, [])
    assert "venue" in res_bldg["scene_labels"] and len(res_bldg["visual_sig"]) == 24

    # 2. Curved floral mandap (diagonal/curved arcs, 0 faces) -> mandap/decor
    mandap = Image.new("RGB", (640, 360), (245, 230, 235))
    dm = ImageDraw.Draw(mandap)
    for cx in range(60, 600, 70):
        for cy in range(60, 320, 70):
            dm.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], outline=(200, 40, 120), width=4)
    res_mandap = analyze_scene(mandap, [])
    assert "mandap" in res_mandap["scene_labels"]

    # 3. Fire ritual (bright orange flame core in lower half + warm saturated room, 2 faces)
    fire = Image.new("RGB", (640, 360), (180, 90, 20))
    df = ImageDraw.Draw(fire)
    df.ellipse([240, 200, 400, 340], fill=(255, 165, 10))
    res_fire = analyze_scene(fire, [(120, 60, 60, 70), (460, 60, 60, 70)])
    assert "fire" in res_fire["scene_labels"] and "ritual" in res_fire["scene_labels"]

    # 4. Intimate close-up ritual (2 large faces >= 22% height, indoor) -> thaali/close
    indoor = Image.new("RGB", (640, 360), (160, 130, 110))
    res_close = analyze_scene(indoor, [(200, 90, 80, 100), (340, 95, 80, 100)])
    assert "thaali" in res_close["scene_labels"] and "close" in res_close["scene_labels"]

    # 5. Full-length walking couple (2 small faces <= 12% height near top) -> walking
    res_walk = analyze_scene(indoor, [(280, 40, 30, 35), (330, 42, 30, 35)])
    assert "walking" in res_walk["scene_labels"]


def test_dynamic_framing_and_subscene_matching():
    from app.services.layer_info_fill import apply_layer_info
    from app.services.slot_layer_info import parse_layer_info

    class Ident:
        def __init__(self, i, r):
            self.id, self.role_key = i, r

    by_role = {"bride": [Ident(1, "bride")], "groom": [Ident(2, "groom")]}
    s_close = apply_layer_info(
        SlotIn(id="close", aspect=1.8, order=0, sheet="s1"),
        parse_layer_info("placing: thaali ritual (close) | rule: bride+groom(2) | edit: natural", event="wedding"),
        by_role,
    )
    s_wide = apply_layer_info(
        SlotIn(id="wide", aspect=1.8, order=1, sheet="s1"),
        parse_layer_info("placing: couple (wide) | rule: bride+groom(2) | edit: natural", event="wedding"),
        by_role,
    )
    s_walk = apply_layer_info(
        SlotIn(id="walk", aspect=2.0, order=2, sheet="s1"),
        parse_layer_info("placing: couple walking (wide pill) | rule: bride+groom(2) | edit: natural", event="wedding"),
        by_role,
    )

    p_close = PhotoIn(
        id="p_close", people={"1", "2"}, width=1280, height=720, quality=0.9, shot_type="couple",
        face_boxes=[(420, 200, 150, 200), (680, 200, 150, 200)], series="thaali", words={"thaali", "close"},
    )
    p_wide = PhotoIn(
        id="p_wide", people={"1", "2"}, width=1280, height=720, quality=0.9, shot_type="couple",
        face_boxes=[(520, 160, 90, 115), (680, 160, 90, 115)], series="couple", words=set(),
    )
    # Profile walking couple: only groom recognized + 1 unknown face, small full-body faces.
    p_walk = PhotoIn(
        id="p_walk", people={"2"}, unregistered_faces=1, width=1280, height=720, quality=0.9, shot_type="couple",
        face_boxes=[(560, 90, 55, 68), (660, 92, 55, 68)], series="couple", words={"walking", "full", "body"},
    )
    got = by_id(assign([s_close, s_wide, s_walk], [p_close, p_wide, p_walk]))
    assert got["close"].photo_id == "p_close"
    assert got["wide"].photo_id == "p_wide"
    assert got["walk"].photo_id == "p_walk"


def test_group_photo_is_gated_out_of_couple_slot():
    s_couple = SlotIn(id="c", required={"1", "2"}, min_count=2, max_count=2, shot_type="couple", aspect=1.8, order=0, allow_uncovered=True)
    s_group = SlotIn(id="g", required={"1", "2"}, min_count=3, max_count=5, shot_type="group", aspect=1.8, order=1, allow_uncovered=True)
    p_group = PhotoIn(
        id="five_people", people=set(), unregistered_faces=2, width=1280, height=720, quality=0.9, shot_type="group",
        face_boxes=[(200, 200, 60, 70), (350, 200, 60, 70), (500, 200, 60, 70), (650, 200, 60, 70), (800, 200, 60, 70)],
    )
    p_couple = PhotoIn(
        id="two_people", people={"1"}, unregistered_faces=1, width=1280, height=720, quality=0.9, shot_type="couple",
        face_boxes=[(450, 200, 90, 110), (700, 200, 90, 110)],
    )
    got = by_id(assign([s_couple, s_group], [p_group, p_couple]))
    assert got["c"].photo_id == "two_people"
    assert got["g"].photo_id == "five_people"


def test_per_sheet_visual_diversity_avoids_identical_histograms_and_repeats():
    s1 = SlotIn(id="s1", required={"1", "2"}, min_count=2, max_count=2, shot_type="couple", aspect=1.8, order=0, sheet="sh1")
    s2 = SlotIn(id="s2", required={"1", "2"}, min_count=2, max_count=2, shot_type="couple", aspect=1.8, order=1, sheet="sh1")
    s3 = SlotIn(id="s3", required={"1", "2"}, min_count=2, max_count=2, shot_type="couple", aspect=1.8, order=2, sheet="sh2")
    sig_warm = [1.0, 0.0, 0.0, 0.0]
    sig_cool = [0.0, 0.0, 1.0, 0.0]
    boxes = [(450, 200, 90, 110), (700, 200, 90, 110)]
    p1 = PhotoIn(id="p1", people={"1", "2"}, face_boxes=boxes, width=1280, height=720, quality=0.9, shot_type="couple", group="g1", visual_sig=sig_warm)
    p2 = PhotoIn(id="p2", people={"1", "2"}, face_boxes=boxes, width=1280, height=720, quality=0.9, shot_type="couple", group="g1", visual_sig=sig_warm)
    p3 = PhotoIn(id="p3", people={"1", "2"}, face_boxes=boxes, width=1280, height=720, quality=0.89, shot_type="couple", group="g2", visual_sig=sig_cool)
    got = by_id(assign([s1, s2, s3], [p1, p2, p3]))
    # Sheet sh1 must NEVER contain both copies of group g1!
    sh1_groups = {"g1" if got[k].photo_id in ("p1", "p2") else "g2" for k in ("s1", "s2")}
    assert sh1_groups == {"g1", "g2"}


def test_multi_face_wide_scene_keeps_full_cover_zoom_without_clipping():
    from app.services.fill_assign import crop_zoom, fill_crop

    # 3 people spanning left-to-right near top of a 16:9 photo (like kanya ritual):
    # face y=90, h=160 has heuristic crown y-0.6*h < 0, but heads are inside the frame.
    faces_3 = [
        (261.0, 115.0, 88.0, 135.0),
        (699.0, 157.0, 88.0, 125.0),
        (922.0, 90.0, 95.0, 160.0),
    ]
    rect_psd = {"points": [[0.001, 0.003], [0.001, 0.997], [0.999, 0.997], [0.999, 0.003]]}
    crop3 = fill_crop(1280, 720, faces_3, 1.793, rect_psd)
    assert crop_zoom(1280, 720, crop3, 1.793) == 1.0
    assert crop3[0] == 0.0 and crop3[2] == 1280.0

    # 2 people near opposite edges of a wide ritual slot (like Iyer + groom at homam):
    faces_2 = [
        (195.0, 77.0, 106.0, 154.0),
        (938.0, 90.0, 99.0, 136.0),
    ]
    notch_psd = {
        "points": [
            [0.001, 0.002], [0.001, 0.998], [0.078, 0.998], [0.079, 0.647],
            [0.498, 0.647], [0.499, 0.998], [0.508, 0.998], [0.509, 0.647],
            [0.856, 0.647], [0.858, 0.998], [0.999, 0.998], [0.999, 0.002],
        ]
    }
    crop2 = fill_crop(1280, 720, faces_2, 2.893, notch_psd)
    assert crop_zoom(1280, 720, crop2, 2.893) == 1.0
    assert crop2[0] == 0.0 and crop2[2] == 1280.0

    # Couple with high faces in a slot whose PSD contour sits at v=0.009:
    faces_walk = [
        (428.0, 60.0, 76.0, 98.0),
        (801.0, 101.0, 71.0, 90.0),
    ]
    inset_psd = {"points": [[0.002, 0.009], [0.002, 0.996], [0.999, 0.996], [0.999, 0.009]]}
    crop_w = fill_crop(1280, 720, faces_walk, 2.013, inset_psd)
    assert crop_zoom(1280, 720, crop_w, 2.013) == 1.0
    assert crop_w[0] == 0.0 and crop_w[2] == 1280.0


def test_zero_cross_sheet_repeats_when_enough_distinct_photos_exist():
    from app.services.fill_assign import offer_spare_frames

    # 4 required slots across 2 sheets, 4 distinct photos + 2 near-duplicate culled copies.
    slots = [
        SlotIn(id=f"s{i}", sheet="A" if i < 2 else "B", aspect=1.5, min_count=0, max_count=5)
        for i in range(4)
    ]
    photos = [
        PhotoIn(id=f"p{i}", group=f"g{i}", width=1280, height=720)
        for i in range(4)
    ] + [
        PhotoIn(id="dup0", group="g0", culled=True, width=1280, height=720),
        PhotoIn(id="dup1", group="g1", culled=True, width=1280, height=720),
    ]
    offered = offer_spare_frames(slots, photos, set())
    placed = assign(slots, offered)
    used_ids = [p.photo_id for p in placed if p.photo_id]
    group_by_id = {p.id: p.group for p in photos}
    used_groups = [group_by_id[pid] for pid in used_ids]
    assert len(used_ids) == 4
    assert len(set(used_ids)) == 4
    assert len(set(used_groups)) == 4  # zero repeats across ANY sheets


def test_panoramic_capsule_rejects_staggered_head_clipping_and_prefers_clean_couple():
    from app.services.fill_assign import fill_crop, image_gate
    from app.services.slot_mask import head_chin_clearance

    # Ultra-thin capsule slot (aspect ~5.34, rounded pill left end)
    capsule_mask = {
        "kind": "polygon",
        "points": [
            [0.08, 0.0], [1.0, 0.0], [1.0, 1.0], [0.08, 1.0],
            [0.03, 0.88], [0.0, 0.5], [0.03, 0.12],
        ],
    }
    capsule = SlotIn(
        id="cap1",
        required={"bride", "groom"},
        names={"bride": "Priya", "groom": "Arun"},
        min_count=2,
        max_count=2,
        aspect=5.34,
        mask=capsule_mask,
        allow_uncovered=True,
        series="couple",
    )
    # 3-person staggered-height photo (tallest crown to lowest chin = ~38.5% > 33.3% capsule slice)
    staggered = PhotoIn(
        id="staggered",
        people={"bride", "mother", "father"},
        face_boxes=[
            (261.0, 115.0, 88.0, 135.0),
            (699.0, 157.0, 88.0, 125.0),
            (922.0, 90.0, 95.0, 160.0),
        ],
        width=1280,
        height=720,
        quality=0.95,
        shot_type="group",
        series="kanya",
    )
    # Clean wide couple photo (crown-to-chin = ~29.6% < 33.3% capsule slice)
    clean_couple = PhotoIn(
        id="clean_couple",
        people={"bride", "groom"},
        face_boxes=[
            (460.0, 140.0, 92.0, 110.0),
            (720.0, 165.0, 86.0, 105.0),
        ],
        width=1280,
        height=720,
        quality=0.80,
        shot_type="couple",
        series="couple",
    )
    # Staggered photo must fail image_gate for the capsule; clean couple must pass!
    assert image_gate(capsule, staggered) is not None
    assert image_gate(capsule, clean_couple) is None

    # Clean couple's fill_crop must achieve full crown+chin clearance inside the capsule mask
    fc = fill_crop(clean_couple.width, clean_couple.height, clean_couple.face_boxes, capsule.aspect, capsule.mask)
    ok, sev = head_chin_clearance(clean_couple.face_boxes, clean_couple.width, clean_couple.height, fc, capsule_mask["points"])
    assert ok and sev == 0.0

    # Even if staggered photo had higher quality or spare advantage, assign() picks clean_couple
    placed = by_id(assign([capsule], [staggered, clean_couple]))
    assert placed["cap1"].photo_id == "clean_couple"


def test_panoramic_capsule_even_in_least_bad_fallback_avoids_head_clipping():
    # Even when clean photo is a spare (+SPARE_PENALTY) and lacks exact series match,
    # a head-clipping photo in a panoramic capsule must still lose to a clean-fitting photo.
    capsule = SlotIn(
        id="cap2",
        required={"bride", "groom"},
        names={"bride": "Priya", "groom": "Arun"},
        min_count=2,
        max_count=2,
        aspect=5.92,
        mask={"kind": "polygon", "points": [[0.05, 0.0], [1.0, 0.0], [1.0, 1.0], [0.05, 1.0], [0.0, 0.5]]},
        allow_uncovered=True,
        series="saptapadi",
    )
    clipping = PhotoIn(
        id="clipping",
        people={"bride", "groom"},
        face_boxes=[(400.0, 100.0, 130.0, 180.0), (700.0, 180.0, 130.0, 180.0)],
        width=1280,
        height=720,
        quality=0.95,
        shot_type="couple",
        series="saptapadi",
    )
    clean_spare = PhotoIn(
        id="clean_spare",
        people={"bride", "groom"},
        face_boxes=[(420.0, 200.0, 72.0, 88.0), (760.0, 210.0, 70.0, 86.0)],
        width=1280,
        height=720,
        quality=0.75,
        shot_type="couple",
        series="couple",
        spare=True,
    )
    placed = by_id(assign([capsule], [clipping, clean_spare]))
    assert placed["cap2"].photo_id == "clean_spare"


def test_five_couple_capsules_place_five_distinct_photos_including_fire_couple_with_bg_face():
    from app.services.fill_assign import fill_crop, image_gate
    from app.services.slot_mask import head_chin_clearance

    capsule_mask = {
        "kind": "polygon",
        "points": [
            [0.06, 0.0], [1.0, 0.0], [1.0, 1.0], [0.06, 1.0],
            [0.02, 0.85], [0.0, 0.5], [0.02, 0.15],
        ],
    }
    slots = [
        SlotIn(id="c1", sheet="S4", required={"bride", "groom"}, min_count=2, max_count=2, aspect=5.34, mask=capsule_mask, allow_uncovered=True, series="couple", order=0),
        SlotIn(id="c2", sheet="S4", required={"bride", "groom"}, min_count=2, max_count=2, aspect=5.92, mask=capsule_mask, allow_uncovered=True, series="saptapadi", order=1),
        SlotIn(id="c4", sheet="S4", required={"bride", "groom"}, min_count=2, max_count=2, aspect=6.13, mask=capsule_mask, allow_uncovered=True, series="couple", order=2),
        SlotIn(id="c5", sheet="S4", required={"bride", "groom"}, min_count=2, max_count=2, aspect=4.86, mask=capsule_mask, allow_uncovered=True, series="couple", order=3),
        SlotIn(id="c6", sheet="S4", required={"bride", "groom"}, min_count=2, max_count=2, aspect=4.16, mask=capsule_mask, allow_uncovered=True, series="couple", order=4),
    ]
    # 5 distinct clean couple photos (including a fire/homam couple with a tiny background face)
    # plus a duplicate copy of wide_1 to verify zero same-sheet repeats.
    fire_couple = PhotoIn(
        id="fire_couple", group="fire_couple", people={"bride", "groom"},
        face_boxes=[(907.0, 94.0, 61.0, 77.0), (279.0, 54.0, 67.0, 84.0), (158.0, 419.0, 35.0, 47.0)],
        width=1280, height=720, quality=0.85, shot_type="couple", series="saptapadi",
    )
    photos = [
        PhotoIn(id="wide_1", group="wide_1", people={"bride", "groom"}, face_boxes=[(696.0, 180.0, 80.0, 94.0), (506.0, 120.0, 84.0, 112.0)], width=1280, height=720, quality=0.85, shot_type="couple", series="couple"),
        PhotoIn(id="wide_1_dup", group="wide_1", people={"bride", "groom"}, face_boxes=[(696.0, 180.0, 80.0, 94.0), (506.0, 120.0, 84.0, 112.0)], width=1280, height=720, quality=0.85, shot_type="couple", series="couple", spare=True),
        fire_couple,
        PhotoIn(id="walk", group="walk", people={"bride", "groom"}, face_boxes=[(507.0, 63.0, 54.0, 69.0), (684.0, 96.0, 51.0, 64.0)], width=1280, height=720, quality=0.85, shot_type="couple", series="couple"),
        PhotoIn(id="turban", group="turban", people={"bride", "groom"}, face_boxes=[(473.0, 91.0, 106.0, 122.0), (701.0, 139.0, 96.0, 121.0)], width=1280, height=720, quality=0.85, shot_type="couple", series="couple"),
        PhotoIn(id="floral", group="floral", people={"bride", "groom"}, face_boxes=[(801.0, 101.0, 71.0, 90.0), (428.0, 60.0, 76.0, 98.0)], width=1280, height=720, quality=0.85, shot_type="couple", series="saptapadi"),
    ]
    # Fire couple with tiny background face must pass image_gate for Capsule 2
    assert image_gate(slots[1], fire_couple) is None

    placed = by_id(assign(slots, photos))
    group_by_id = {p.id: p.group for p in photos}
    used_groups = [group_by_id[placed[s.id].photo_id] for s in slots if placed[s.id].photo_id]
    assert len(used_groups) == 5
    assert len(set(used_groups)) == 5  # 0 same-sheet repeats!
    assert "fire_couple" in used_groups

    # Verify primary faces of every placed photo have clean crown+chin clearance
    photo_by_id = {p.id: p for p in photos}
    for s in slots:
        p = photo_by_id[placed[s.id].photo_id]
        fc = fill_crop(p.width, p.height, p.face_boxes, s.aspect, s.mask)
        head = max(f[3] for f in p.face_boxes)
        prim = [f for f in p.face_boxes if f[3] >= 0.65 * head]
        ok, sev = head_chin_clearance(prim, p.width, p.height, fc, capsule_mask["points"])
        assert ok and sev == 0.0
