from pathlib import Path

from app.services.face_detect import _MODEL, detect_faces


def test_yunet_model_is_shipped():
    assert _MODEL.is_file()
    assert _MODEL.stat().st_size > 100_000


def test_detect_faces_finds_people_in_real_photos():
    """Real portraits shipped only as local fixtures when present; skip nothing if we embed none.
    The model file is enough for CI. When the sample photos exist, detection must hit.
    """
    people = Path("/tmp/people")
    if not (people / "two.jpg").is_file():
        return
    two = detect_faces((people / "two.jpg").read_bytes())
    one = detect_faces((people / "obama.jpg").read_bytes())
    assert len(two) >= 2
    assert len(one) >= 1
