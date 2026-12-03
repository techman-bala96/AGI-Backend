from app.services.crop import crop_cuts_people, smart_crop_service


def _px(region, w, h):
    return (region[0] * w, region[1] * h, region[2] * w, region[3] * h)


def test_three_people_ritual_keeps_every_head_and_shoulder():
    # bride left, mother centre, father right: a wide group in a 4:3 file
    faces = [[90, 260, 190, 380], [430, 220, 530, 340], [790, 200, 900, 330]]
    meta = {"width": 1024, "height": 768}
    region = smart_crop_service.calculate_crop(meta, faces, 1.33)
    assert region is not None
    assert abs(region[2] * 1024 / (region[3] * 768) - 1.33) < 0.02
    assert not crop_cuts_people(_px(region, 1024, 768), faces)


def test_narrow_window_refuses_a_group_instead_of_cutting():
    faces = [[90, 260, 190, 380], [430, 220, 530, 340], [790, 200, 900, 330]]
    assert smart_crop_service.calculate_crop({"width": 1024, "height": 768}, faces, 0.5) is None


def test_head_touching_file_top_is_refused():
    faces = [[400, 10, 520, 150]]
    assert smart_crop_service.calculate_crop({"width": 1024, "height": 768}, faces, 1.0) is None


def test_single_portrait_has_headroom_and_exact_aspect():
    faces = [[450, 200, 570, 340]]
    region = smart_crop_service.calculate_crop({"width": 1024, "height": 1365}, faces, 0.75)
    assert region is not None
    x, y, w, h = _px(region, 1024, 1365)
    assert abs(w / h - 0.75) < 0.01
    hair_top = 200 - 0.6 * 140
    assert hair_top - y >= 0.1 * 140 - 1
    assert x <= 450 - 0.5 * 120 and x + w >= 570 + 0.5 * 120


def test_a_window_through_a_shoulder_counts_as_a_cut():
    faces = [[100, 200, 200, 320]]
    assert crop_cuts_people((130, 0, 600, 700), faces)
    assert crop_cuts_people((0, 0, 230, 700), faces)
    assert not crop_cuts_people((300, 0, 500, 700), faces)
