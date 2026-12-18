"""Layer info (placing | rule | edit) drives photo choice. Rule based, no model calls."""
from app.services.fill_assign import PhotoIn, SlotIn, assign, hungarian_min
from app.services.layer_info_fill import apply_layer_info, edit_ops, effective_info, photo_kind_for, series_of, words_of
from app.services.slot_layer_info import parse_layer_info


class Ident:
    def __init__(self, id, role_key):
        self.id, self.role_key = id, role_key


def _slot(sid, text, order=0, aspect=1.8, by_role=None):
    return apply_layer_info(SlotIn(id=sid, aspect=aspect, order=order), parse_layer_info(text, event="wedding"), by_role or {})


def _photo(name, faces, w=1280, h=720, **kw):
    ser = series_of(name)
    return PhotoIn(id=name, face_boxes=faces, width=w, height=h, quality=0.5, shot_type=photo_kind_for(ser, len(faces)),
                   series=ser, words=words_of(name), **kw)


TWO = [(400, 250, 90, 120), (700, 250, 90, 120)]


def test_series_words():
    assert series_of("thaali ritual (close)") == "thaali"
    assert series_of("couple ritual with fire (wide)") == "saptapadi"
    assert series_of("fire ritual, groom with priest (wide)") == "ritual"
    assert series_of("gen-wt-34-candids.jpg") == "friends"
    assert series_of("venue / building (wide)") == "venue"


def test_rule_sets_count_shot_and_unchecked_roles():
    s = _slot("a", "placing: groom solo (upper body) | rule: groom(1) | edit: warm tone", aspect=0.7)
    assert (s.min_count, s.max_count, s.shot_type, s.series, s.edit) == (1, 1, "portrait", "groom", "warm tone")
    assert s.unchecked_roles == ["groom"] and s.required == set()
    assert edit_ops("warm tone")[0]["op"] == "white_balance"
    assert edit_ops("natural") == []


def test_registered_main_roles_become_required_people():
    by_role = {"bride": [Ident(7, "bride")], "groom": [Ident(8, "groom")]}
    s = _slot("a", "placing: couple (wide) | rule: bride+groom(2) | edit: natural", by_role=by_role)
    assert s.required == {"7", "8"} and s.unchecked_roles == []


def test_placing_series_keeps_one_series_together():
    slots = [
        _slot("s1", "placing: thaali ritual (close) | rule: bride+groom(2) | edit: natural", order=0),
        _slot("s2", "placing: thaali ritual (close) | rule: bride+groom(2) | edit: natural", order=1),
        _slot("s3", "placing: saptapadi ritual (wide) | rule: bride+groom(2) | edit: natural", order=2),
    ]
    photos = [_photo("a-saptapadi.jpg", TWO), _photo("b-thaali.jpg", TWO), _photo("c-couple.jpg", TWO), _photo("d-thaali.jpg", TWO)]
    got = {p.slot_id: p.photo_id for p in assign(slots, photos)}
    assert {got["s1"], got["s2"]} == {"b-thaali.jpg", "d-thaali.jpg"}
    assert got["s3"] == "a-saptapadi.jpg"


def test_least_bad_fill_instead_of_empty_and_flagged():
    # A very wide pill: no crop keeps both heads whole, so the gate rejects every photo.
    s = _slot("pill", "placing: couple (wide pill) | rule: bride+groom(2) | edit: natural", aspect=6.0)
    tall_faces = [(400, 100, 150, 400), (700, 100, 150, 400)]
    got = assign([s], [_photo("x-couple.jpg", tall_faces)])[0]
    assert got.photo_id == "x-couple.jpg"
    assert got.match == "partial" and "Least-bad fill" in got.warning


def test_venue_slot_takes_the_place_photo():
    s = _slot("v", "placing: venue / building (wide) | rule: none | edit: natural")
    got = assign([s], [_photo("wt-07-couple.jpg", TWO), _photo("wt-01-venue.jpg", [(100, 500, 20, 30)])])[0]
    assert got.photo_id == "wt-01-venue.jpg"


def test_album_override_wins():
    tpl = parse_layer_info("placing: couple (wide) | rule: bride+groom(2) | edit: natural")
    over = parse_layer_info("placing: couple (wide) | rule: bride+groom(2) | edit: b&w")
    assert effective_info({"layer_info": tpl, "layer_info_override": over})["edit"]["preset"] == "b&w"
    assert effective_info({}) is None


def test_hungarian_padding_keeps_optimum():
    import itertools
    import random

    rnd = random.Random(3)
    for _ in range(300):
        n, m = rnd.randint(1, 5), rnd.randint(1, 6)
        cost = [[rnd.choice([400.0, 300.0, 50.0, rnd.uniform(-500, 100)]) for _ in range(m)] for _ in range(n)]
        pairs = hungarian_min(cost)
        got = sum(cost[i][j] for i, j in pairs)
        if n <= m:
            best = min(sum(cost[i][p[i]] for i in range(n)) for p in itertools.permutations(range(m), n))
        else:
            best = min(sum(cost[p[j]][j] for j in range(m)) for p in itertools.permutations(range(n), m))
        assert len(pairs) == min(n, m) and abs(got - best) < 1e-6
