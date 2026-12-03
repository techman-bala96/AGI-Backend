"""Face detection that runs from the YuNet file shipped with this repo.

InsightFace is not required. The process does not download a model.
"""
from __future__ import annotations

import numpy as np

from .yunet_faces import detect_faces, face_embedding


class FaceIntelligence:
    def detect_and_embed(self, image_bgr: np.ndarray) -> list[dict]:
        found = []
        for face in detect_faces(image_bgr):
            found.append(
                {
                    "bbox": face["bbox"],
                    "embedding": face_embedding(image_bgr, face["bbox"]),
                    "landmark": [face["eyes"], face["nose"], face["mouth"]],
                    "score": float(face["score"]),
                    "eye_open": face["eye_open"],
                    "smile": face["smile"],
                }
            )
        return found


_face_intelligence: "FaceIntelligence | None" = None
_face_init_error: Exception | None = None


def __getattr__(name: str):
    if name == "face_intelligence":
        return get_face_intelligence()
    raise AttributeError(name)


def get_face_intelligence() -> "FaceIntelligence":
    """Load ArcFace on first use so the API can boot without the model pack."""
    global _face_intelligence, _face_init_error
    if _face_intelligence is not None:
        return _face_intelligence
    if _face_init_error is not None:
        raise _face_init_error
    try:
        _face_intelligence = FaceIntelligence()
        return _face_intelligence
    except Exception as exc:
        _face_init_error = exc
        raise
