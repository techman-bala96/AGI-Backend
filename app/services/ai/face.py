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


face_intelligence = FaceIntelligence()
