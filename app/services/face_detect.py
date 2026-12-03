"""Face boxes for the registry step. Uses OpenCV's frontal cascade."""
from __future__ import annotations

import numpy as np


def detect_faces(data: bytes) -> list[dict]:
    import cv2

    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return []
    height, width = img.shape[:2]
    if width <= 0 or height <= 0:
        return []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes = cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=5, minSize=(32, 32))
    faces = []
    for x, y, w, h in boxes:
        faces.append(
            {
                "x": round(float(x) / width, 4),
                "y": round(float(y) / height, 4),
                "width": round(float(w) / width, 4),
                "height": round(float(h) / height, 4),
            }
        )
    return faces
