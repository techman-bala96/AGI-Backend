"""Face boxes for the registry step.

YuNet (OpenCV FaceDetectorYN) is the detector. The Haar cascade is only a
fallback for older OpenCV builds that still ship CascadeClassifier.
"""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

_MODEL = Path(__file__).resolve().parent.parent / "static" / "models" / "face_detection_yunet_2023mar.onnx"


# Faces are found on a copy no longer than this on its long side; boxes are
# scaled back to the full photo. Camera originals (6000 px) detect ~20x faster.
_DETECT_EDGE = 1600
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _yunet_model():
    """One detector for the whole process (it used to be rebuilt for every new photo size)."""
    import cv2

    if not hasattr(cv2, "FaceDetectorYN") or not _MODEL.is_file():
        return None
    return cv2.FaceDetectorYN.create(str(_MODEL), "", (320, 320), 0.6, 0.3, 5000)


def _boxes_yunet(img) -> list[tuple[float, float, float, float]]:
    import cv2

    height, width = img.shape[:2]
    det = _yunet_model()
    if det is None:
        return []
    scale = min(1.0, _DETECT_EDGE / max(width, height, 1))
    small = img if scale >= 1.0 else cv2.resize(img, (max(1, int(width * scale)), max(1, int(height * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    with _lock:  # the detector is shared between upload threads
        det.setInputSize((sw, sh))
        _score, faces = det.detect(small)
    if faces is None:
        return []
    boxes = []
    for row in faces:
        x, y, w, h = (float(row[0]) / scale, float(row[1]) / scale, float(row[2]) / scale, float(row[3]) / scale)
        if w < 8 or h < 8:
            continue
        boxes.append((x, y, w, h))
    return boxes


@lru_cache(maxsize=1)
def _haar():
    import cv2

    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return None if cascade.empty() else cascade


def _boxes_haar(img) -> list[tuple[float, float, float, float]]:
    import cv2

    if not hasattr(cv2, "CascadeClassifier"):
        return []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    cascade = _haar()
    if cascade is None:
        return []
    found = cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=5, minSize=(32, 32))
    return [(float(x), float(y), float(w), float(h)) for x, y, w, h in found]


def face_boxes(img) -> list[tuple[float, float, float, float]]:
    boxes = _boxes_yunet(img)
    if boxes:
        return boxes
    return _boxes_haar(img)


def detect_faces(data: bytes) -> list[dict]:
    import cv2

    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return []
    height, width = img.shape[:2]
    if width <= 0 or height <= 0:
        return []
    faces = []
    for x, y, w, h in face_boxes(img):
        faces.append(
            {
                "x": round(max(0.0, x) / width, 4),
                "y": round(max(0.0, y) / height, 4),
                "width": round(min(w, width) / width, 4),
                "height": round(min(h, height) / height, 4),
            }
        )
    return faces
