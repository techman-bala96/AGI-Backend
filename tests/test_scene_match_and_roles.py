from types import SimpleNamespace

from app.services.role_pack_seed import ROLE_PACKS, packs_with_shared, EVENT_TYPE_SEEDS
from app.services.scene_match import has_defect, scene_relevance_score


def test_role_packs_cover_required_events():
    slugs = {p["slug"] for p in ROLE_PACKS}
    for required in (
        "wedding",
        "reception",
        "engagement",
        "baby_shower",
        "birthday",
        "retirement",
        "corporate",
    ):
        assert required in slugs
    # Shared photographer present in every pack
    for pack in packs_with_shared():
        keys = {r["key"] for r in pack["roles"]}
        assert "photographer" in keys
        assert "unassigned" in keys


def test_event_type_seeds_bind_role_packs():
    pack_slugs = {p["slug"] for p in ROLE_PACKS}
    for _name, _slug, _desc, pack in EVENT_TYPE_SEEDS:
        assert pack in pack_slugs


def test_scene_relevance_prefers_matching_objects():
    img = SimpleNamespace(
        objects=[SimpleNamespace(label="entrance"), SimpleNamespace(label="decor")],
        technical_metadata={},
        filename="IMG_entrance.jpg",
        faces=[],
        quality_score=0.8,
        cull_status=None,
    )
    score = scene_relevance_score(
        img, scene_type="entrance", chapter="reception", required_objects=["decor"]
    )
    assert score > 0.4


def test_defect_rejects_culled_and_closed_eyes():
    bad = SimpleNamespace(
        cull_status="culled",
        quality_score=0.9,
        technical_metadata={},
        faces=[],
    )
    assert has_defect(bad) is True
    eyes = SimpleNamespace(
        cull_status=None,
        quality_score=0.9,
        technical_metadata={"sharpness": 500},
        faces=[SimpleNamespace(eye_open_score=0.05), SimpleNamespace(eye_open_score=0.1)],
    )
    assert has_defect(eyes) is True
    good = SimpleNamespace(
        cull_status="active",
        quality_score=0.8,
        technical_metadata={"sharpness": 400},
        faces=[SimpleNamespace(eye_open_score=0.9)],
    )
    assert has_defect(good) is False
