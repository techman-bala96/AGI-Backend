from app.services.fill_assign import PhotoIn, SlotIn, assign
from app.services.slot_mask import (
    circle_mask,
    diamond_mask,
    people_inside_mask,
    point_in_polygon,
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
