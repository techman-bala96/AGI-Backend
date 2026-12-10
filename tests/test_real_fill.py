"""Face and body safe cover crops for the real PSD sheets."""
from app.services.real_fill import JOINTS, JOINT_GAP, Frame, Photo, assign, best_crop, head_box


def couple(w=1280, h=720):
    # Two standing people, faces 70 px tall, feet near the bottom.
    faces = [(520, 120, 60, 70), (700, 130, 60, 70)]
    people = [(470, 60, 170, 640), (650, 70, 170, 630)]
    return Photo(id="couple", width=w, height=h, faces=faces, people=people, name="couple")


def inside(box, crop):
    x, y, w, h = box
    cx, cy, cw, ch = crop
    return x >= cx - 0.5 and y >= cy - 0.5 and x + w <= cx + cw + 0.5 and y + h <= cy + ch + 0.5


def test_cover_crop_has_exact_frame_shape_and_stays_in_photo():
    photo = couple()
    for aspect in (0.4, 0.8, 1.0, 1.8, 4.0):
        fit = best_crop(photo, Frame(id="f", aspect=aspect, area=0.1))
        if fit is None:
            continue
        x, y, w, h = fit.crop
        assert abs(w / h - aspect) < 1e-6
        assert x >= -1e-6 and y >= -1e-6 and x + w <= photo.width + 1e-6 and y + h <= photo.height + 1e-6


def test_heads_are_never_cut():
    photo = couple()
    for aspect in (0.35, 0.6, 1.0, 1.5, 2.4, 3.5):
        fit = best_crop(photo, Frame(id="f", aspect=aspect, area=0.1))
        if fit is not None:
            for face in photo.faces:
                assert inside(head_box(face), fit.crop)


def test_frame_edge_avoids_joints():
    photo = couple()
    for aspect in (1.2, 1.6, 2.0, 2.6):
        fit = best_crop(photo, Frame(id="f", aspect=aspect, area=0.1))
        if fit is None:
            continue
        bottom = fit.crop[1] + fit.crop[3]
        if bottom >= photo.height - 0.5:
            continue
        for fx, fy, fw, fh in photo.faces:
            top, unit = fy - 0.6 * fh, 1.45 * fh
            depth = (bottom - top) / unit
            assert all(abs(depth - j) > JOINT_GAP - 1e-6 for j in JOINTS)


def test_mask_keeps_heads_in_the_visible_part():
    photo = couple()
    # Only the left half of the frame is visible.
    mask = [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]
    fit = best_crop(photo, Frame(id="f", aspect=1.0, area=0.1, mask=mask))
    if fit is not None:
        x, y, w, h = fit.crop
        for face in photo.faces:
            hx, hy, hw, hh = head_box(face)
            assert hx + hw <= x + 0.5 * w + 1


def test_unplaceable_photo_is_refused():
    # A face cut by the photo edge can never be shown whole.
    cut = Photo(id="cut", width=1000, height=800, faces=[(-30, 100, 80, 90)], people=[], name="cut")
    assert best_crop(cut, Frame(id="f", aspect=1.0, area=0.1)) is None


def test_assignment_uses_each_photo_once_and_hero_gets_people():
    photos = [
        couple(),
        Photo(id="detail", width=1280, height=720, faces=[], people=[], name="detail"),
        Photo(id="single", width=864, height=1152, faces=[(400, 200, 90, 110)], people=[(320, 120, 260, 1000)], name="single"),
    ]
    frames = [Frame(id="hero", aspect=1.6, area=0.5), Frame(id="tall", aspect=0.6, area=0.1), Frame(id="strip", aspect=4.0, area=0.05)]
    placed = assign(frames, photos)
    ids = [p.id for p, _ in placed.values()]
    assert len(ids) == len(set(ids))
    assert placed["hero"][0].id == "couple"
    assert placed["tall"][0].id == "single"
    assert placed["strip"][0].id == "detail"
