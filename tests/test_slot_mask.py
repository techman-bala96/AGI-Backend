from app.services.fill_assign import PhotoIn, SlotIn, assign
from app.services.story_order import chapter_of
from app.services.fill_assign import fuse_compound_groups
from app.services.slot_mask import (
    _inside_visible,
    circle_mask,
    diamond_mask,
    face_on_seam,
    people_inside_mask,
    point_in_polygon,
    shared_seams,
)


def _place(mask, photo):
    slot = SlotIn(
        id="hole",
        required={"bride"},
        names={"bride": "Ananya"},
        min_count=1,
        max_count=1,
        aspect=1,
        shot_type="portrait",
        mask=mask,
    )
    return {row.slot_id: row for row in assign([slot], [photo])}["hole"]


def test_circle_accepts_a_centred_portrait_and_rejects_a_wide_group():
    portrait = PhotoIn(
        id="portrait",
        people={"bride"},
        width=1000,
        height=1200,
        face_boxes=[(390, 320, 200, 240)],
        quality=0.8,
    )
    group = PhotoIn(
        id="group",
        people={"bride", "groom"},
        width=1800,
        height=1000,
        face_boxes=[(120, 200, 260, 300), (1200, 180, 280, 300)],
        quality=0.9,
        shot_type="couple",
    )
    chosen = _place(circle_mask(), portrait)
    assert chosen.photo_id == "portrait"
    rejected = _place(circle_mask(), group)
    assert rejected.photo_id is None


def test_a_wide_slot_keeps_a_circle_instead_of_an_oval():
    wide = circle_mask(aspect=2.2)
    assert point_in_polygon(0.5, 0.5, wide["points"])
    assert not point_in_polygon(0.05, 0.5, wide["points"])
    assert point_in_polygon(0.5, 0.1, wide["points"])


def test_an_l_and_a_notch_use_the_combined_mask():
    left = SlotIn(id="left", x_pct=0, y_pct=0, w_pct=40, h_pct=30, compound_group="L", compound_fill="one_photo", order=0, aspect=1)
    lower = SlotIn(id="lower", x_pct=0, y_pct=30, w_pct=20, h_pct=40, compound_group="L", compound_fill="one_photo", order=1, aspect=1)
    fused, members = fuse_compound_groups([left, lower])
    assert members["left"] == ["lower"]
    host = next(s for s in fused if s.id == "left")
    parts = host.mask["parts"]
    assert _inside_visible(0.2, 0.1, [], parts, 0)
    assert _inside_visible(0.2, 0.8, [], parts, 0)
    assert not _inside_visible(0.85, 0.8, [], parts, 0)
    outer = {"op": "add", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}
    notch = {"op": "subtract", "points": [[0.2, 0.2], [0.5, 0.2], [0.5, 0.5], [0.2, 0.5]]}
    assert not _inside_visible(0.3, 0.3, [], [outer, notch], 0)
    assert _inside_visible(0.8, 0.8, [], [outer, notch], 0)
    seams = shared_seams(parts)
    assert seams
    assert face_on_seam([(180, 450, 40, 40)], (0, 0, 1000, 1000), seams)
    assert face_on_seam([(180, 80, 40, 40)], (0, 0, 1000, 1000), seams) is None


def test_a_face_on_the_fold_is_rejected_and_one_beside_it_is_kept():
    # Window from 20% to 80% of the spread, so the fold is the middle of the slot.
    spanning = SlotIn(
        id="span",
        required={"bride", "groom"},
        names={"bride": "Ananya", "groom": "Karthik"},
        min_count=2,
        max_count=2,
        aspect=2.2,
        shot_type="couple",
        fold_u=0.5,
        mask={"kind": "rect", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]},
    )
    on_fold = PhotoIn(
        id="fold",
        people={"bride", "groom"},
        width=1000,
        height=600,
        face_boxes=[(455, 150, 50, 70), (500, 150, 50, 70)],
        shot_type="couple",
    )
    clear = PhotoIn(
        id="clear",
        people={"bride", "groom"},
        width=1000,
        height=600,
        face_boxes=[(80, 140, 120, 140), (700, 140, 120, 140)],
        shot_type="couple",
    )
    placed = {row.slot_id: row for row in assign([spanning], [on_fold, clear])}["span"]
    assert placed.photo_id == "clear"


def test_thaali_chapter_beats_an_earlier_entrance_of_the_same_people():
    slot = SlotIn(
        id="thaali",
        required={"bride", "groom"},
        min_count=2,
        max_count=2,
        aspect=1.6,
        shot_type="ritual",
        chapter="thaali",
    )
    entrance = PhotoIn(id="entrance", people={"bride", "groom"}, width=1200, height=800, face_boxes=[(200, 200, 180, 200), (700, 200, 180, 200)], shot_type="ritual", chapter="venue_entrance")
    thaali = PhotoIn(id="thaali_photo", people={"bride", "groom"}, width=1200, height=800, face_boxes=[(220, 180, 180, 200), (680, 180, 180, 200)], shot_type="ritual", chapter="thaali")
    assert chapter_of("thaali_close.jpg") == "thaali"
    placed = {row.slot_id: row for row in assign([slot], [entrance, thaali])}["thaali"]
    assert placed.photo_id == "thaali_photo"


def test_a_detail_slot_does_not_take_a_person():
    slot = SlotIn(id="decor", content="decor", shot_type="detail", aspect=1.4, max_count=0)
    person = PhotoIn(id="bride", people={"bride"}, width=1000, height=800, face_boxes=[(400, 200, 180, 200)])
    assert assign([slot], [person])[0].photo_id is None


def test_points_outside_a_diamond_fail_even_inside_the_box():
    diamond = [(p[0], p[1]) for p in diamond_mask()["points"]]
    assert point_in_polygon(0.5, 0.5, diamond)
    assert not point_in_polygon(0.05, 0.05, diamond)
    crop = (0, 0, 1000, 1000)
    # Face in the corner of the crop, so the head leaves the diamond.
    reason = people_inside_mask([(20, 20, 80, 80)], 1000, 1000, crop, diamond_mask()["points"])
    assert reason
    centre = people_inside_mask([(420, 380, 160, 180)], 1000, 1000, crop, diamond_mask()["points"])
    assert centre is None


def test_head_chin_clearance_detects_vertical_and_rounded_capsule_clipping():
    from app.services.slot_mask import head_chin_clearance

    capsule = [
        [0.08, 0.0], [1.0, 0.0], [1.0, 1.0], [0.08, 1.0],
        [0.03, 0.88], [0.0, 0.5], [0.03, 0.12],
    ]
    # Clean couple inside a 5.34:1 panoramic slice (1280x240)
    clean_faces = [(460.0, 140.0, 92.0, 110.0), (720.0, 165.0, 86.0, 105.0)]
    ok, sev = head_chin_clearance(clean_faces, 1280, 720, (0.0, 75.0, 1280.0, 240.0), capsule)
    assert ok and sev == 0.0

    # Staggered 3-person faces whose crown-to-chin span (~274 px) overflows 240 px slice
    staggered = [
        (261.0, 115.0, 88.0, 135.0),
        (699.0, 157.0, 88.0, 125.0),
        (922.0, 90.0, 95.0, 160.0),
    ]
    ok2, sev2 = head_chin_clearance(staggered, 1280, 720, (0.0, 40.0, 1280.0, 240.0), capsule)
    assert not ok2 and sev2 > 0.0
