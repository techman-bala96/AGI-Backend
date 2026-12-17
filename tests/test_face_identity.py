"""Face matching between registered people and the faces in an uploaded photo."""
import numpy as np

from app.services import face_identity as fi


def _unit(seed: int) -> np.ndarray:
    vec = np.random.default_rng(seed).normal(size=512).astype(np.float32)
    return vec / np.linalg.norm(vec)


def _near(vec: np.ndarray, seed: int, noise: float = 0.6) -> np.ndarray:
    out = vec + noise * _unit(seed) * 1.0
    return out / np.linalg.norm(out)


def test_each_face_goes_to_its_own_person():
    bride, groom = _unit(1), _unit(2)
    faces = [{"embedding": _near(groom, 10)}, {"embedding": _near(bride, 11)}]
    m = fi.match_faces(faces, {"1": bride, "2": groom})
    assert sorted(m["ids"]) == ["1", "2"]
    assert m["unknown"] == 0


def test_stranger_stays_unknown():
    bride = _unit(1)
    m = fi.match_faces([{"embedding": _unit(99)}], {"1": bride})
    assert m["ids"] == [] and m["unknown"] == 1


def test_one_person_is_matched_to_one_face_only():
    bride = _unit(1)
    faces = [{"embedding": _near(bride, 5, 0.3)}, {"embedding": _near(bride, 6, 0.9)}]
    m = fi.match_faces(faces, {"1": bride})
    assert m["ids"] == ["1"] and m["unknown"] == 1


def test_look_alike_is_not_guessed():
    a = _unit(1)
    b = _near(a, 2, 0.05)  # two registered people who look almost the same
    m = fi.match_faces([{"embedding": _near(a, 3, 0.2)}], {"1": a, "2": b})
    assert m["ids"] == []


def test_vectors_round_trip_through_metadata():
    vec = _unit(7)
    meta = {"face_model": fi.MODEL_VERSION, "face_vectors": [{"box": [0, 0, 1, 1], "v": fi._pack(vec)}]}
    faces = fi.stored_faces(meta)
    assert faces and float(faces[0]["embedding"] @ vec) > 0.999
    assert fi.stored_faces({"face_model": "old"}) is None
