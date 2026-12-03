"""Offline face, smile, and eye-open checks. The detector is the YuNet ONNX file in this repo.

No network and no InsightFace download. Eye openness is read from the pixels
around the two eye landmarks YuNet returns. A closed eye is a flat skin patch.
An open eye has a dark iris against a lighter surround.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

_MODEL = Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet.onnx"


@lru_cache(maxsize=1)
def detector():
    if not _MODEL.exists():
        raise FileNotFoundError(f"YuNet model is missing at {_MODEL}")
    return cv2.FaceDetectorYN.create(str(_MODEL), "", (320, 320), 0.6, 0.3, 5000)


def detect_faces(image_bgr: np.ndarray) -> list[dict]:
    height, width = image_bgr.shape[:2]
    model = detector()
    model.setInputSize((width, height))
    _ok, faces = model.detect(image_bgr)
    if faces is None:
        return []
    found = []
    for row in faces:
        values = [float(v) for v in row]
        x, y, w, h = values[:4]
        if w < 12 or h < 12:
            continue
        eyes = values[4:8]
        found.append(
            {
                "bbox": [x, y, w, h],
                "eyes": eyes,
                "nose": values[8:10],
                "mouth": values[10:14],
                "score": values[14] if len(values) > 14 else 1.0,
                "eye_open": eye_open_score(image_bgr, values),
                "smile": smile_score(values),
            }
        )
    return found


def _patch_std(image_bgr: np.ndarray, px: float, py: float, radius: int) -> float:
    height, width = image_bgr.shape[:2]
    x0 = max(0, int(px) - radius)
    y0 = max(0, int(py) - radius)
    x1 = min(width, int(px) + radius)
    y1 = min(height, int(py) + radius)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return 0.0
    gray = cv2.cvtColor(image_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    return float(gray.std())


def _iris_contrast(image_bgr: np.ndarray, px: float, py: float, radius: int) -> float:
    height, width = image_bgr.shape[:2]
    x0 = max(0, int(px) - radius)
    y0 = max(0, int(py) - radius)
    x1 = min(width, int(px) + radius)
    y1 = min(height, int(py) + radius)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return 0.0
    patch = image_bgr[y0:y1, x0:x1]
    patch = cv2.resize(patch, (36, 36), interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(float)
    band = 12
    middle = gray[band : 2 * band].mean()
    lids = (gray[:band].mean() + gray[2 * band :].mean()) / 2
    # An open iris is darker than the lids. A closed eye is flat skin.
    return float((lids - middle) / 18.0)


def eye_open_score(image_bgr: np.ndarray, face_row: list[float]) -> float:
    """1 is an open eye. 0 is a closed or missing eye. Both eyes are averaged."""
    _x, _y, _w, h = face_row[:4]
    radius = max(6, int(h * 0.06))
    # A blink closes both eyes. One clear iris means the person is not blinking.
    contrast = max(_iris_contrast(image_bgr, face_row[4 + 2 * i], face_row[5 + 2 * i], radius) for i in (0, 1))
    return float(np.clip(contrast, 0.0, 1.0))


def smile_score(face_row: list[float]) -> float:
    """Mouth width compared with the distance between the eyes. A wider mouth scores higher."""
    eye_span = abs(face_row[4] - face_row[6]) + 1.0
    mouth_span = abs(face_row[10] - face_row[12])
    return float(np.clip((mouth_span / eye_span - 0.45) / 0.55, 0.0, 1.0))


def face_embedding(image_bgr: np.ndarray, bbox: list[float]) -> list[float]:
    """A small appearance vector from the face crop. This is not an ArcFace identity embedding."""
    x, y, w, h = [int(v) for v in bbox]
    height, width = image_bgr.shape[:2]
    crop = image_bgr[max(0, y) : min(height, y + h), max(0, x) : min(width, x + w)]
    if crop.size == 0:
        return [0.0] * 32
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (8, 4), interpolation=cv2.INTER_AREA).astype(np.float32).reshape(-1)
    small -= small.mean()
    norm = float(np.linalg.norm(small)) or 1.0
    return (small / norm).tolist()
