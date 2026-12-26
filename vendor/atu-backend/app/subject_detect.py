"""Face boxes for the placement gate. YuNet, score high enough to ignore décor."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from app.placement import FaceBox

_MODEL = Path(__file__).resolve().parent / "models" / "face_detection_yunet.onnx"


@lru_cache(maxsize=1)
def _detector():
    if not _MODEL.exists():
        raise FileNotFoundError(f"Missing face model {_MODEL}")
    return cv2.FaceDetectorYN.create(str(_MODEL), "", (320, 320), 0.85, 0.3, 5000)


def detect_faces(image_bgr: np.ndarray) -> list[FaceBox]:
    height, width = image_bgr.shape[:2]
    detector = _detector()
    detector.setInputSize((width, height))
    _ok, faces = detector.detect(image_bgr)
    if faces is None:
        return []
    found: list[FaceBox] = []
    for face in faces:
        x, y, w, h = (float(v) for v in face[:4])
        if w < 12 or h < 12:
            continue
        found.append(FaceBox(x=x, y=y, w=w, h=h))
    return found


def detect_faces_pil(image) -> list[FaceBox]:
    array = np.array(image.convert("RGB"))
    bgr = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
    return detect_faces(bgr)
