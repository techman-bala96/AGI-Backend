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


def decode_photo(data: bytes):
    """Decode an uploaded photo to BGR, turning it upright from its EXIF orientation.

    Phone photos are often stored sideways with an orientation tag; OpenCV applies
    that tag, but Pillow is the fallback for formats OpenCV cannot read (e.g. WEBP
    on some builds).
    """
    import cv2

    if not data:
        return None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is not None:
        return img
    try:
        import io

        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as pil:
            pil = ImageOps.exif_transpose(pil).convert("RGB")
            return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def registration_faces(img, pad: float = 0.35, thumb_edge: int = 320, max_faces: int = 40) -> list[dict]:
    """Faces in a registration photo (one person or a group), left to right.

    Each face carries its box in full-photo pixels and a padded JPEG crop that the
    registry shows and stores as that person's face sample. Uses the same YuNet
    detector as the rest of the registry (small ONNX model, no extra memory).
    """
    import base64

    import cv2

    height, width = img.shape[:2]
    boxes = []
    for box in sorted(face_boxes(img), key=lambda b: b[2] * b[3], reverse=True):
        if all(_iou(box, kept) < 0.4 for kept in boxes):
            boxes.append(box)
    boxes = boxes[:max_faces]
    boxes.sort(key=lambda b: b[0] + b[2] / 2)

    faces = []
    for index, (x, y, w, h) in enumerate(boxes):
        px, py = w * pad, h * pad
        x0 = int(max(0, np.floor(x - px)))
        y0 = int(max(0, np.floor(y - py)))
        x1 = int(min(width, np.ceil(x + w + px)))
        y1 = int(min(height, np.ceil(y + h + py)))
        crop = img[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        ch, cw = crop.shape[:2]
        scale = min(1.0, thumb_edge / max(ch, cw, 1))
        if scale < 1.0:
            crop = cv2.resize(crop, (max(1, int(cw * scale)), max(1, int(ch * scale))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not ok:
            continue
        faces.append(
            {
                "id": index,
                "index": index,
                "bbox": {
                    "x": round(max(0.0, x) / width, 4),
                    "y": round(max(0.0, y) / height, 4),
                    "width": round(min(w, width) / width, 4),
                    "height": round(min(h, height) / height, 4),
                },
                "crop": "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii"),
            }
        )
    return faces
