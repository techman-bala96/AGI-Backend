"""Register an identity from sample photos stored before the album upload."""
from __future__ import annotations

import numpy as np

from ..services.storage import storage_service


def _opencv_descriptor(image_bgr: np.ndarray) -> np.ndarray | None:
    import cv2

    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    boxes = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
    h, w = gray.shape[:2]
    if len(boxes) == 0:
        x, y, bw, bh = int(w * 0.2), int(h * 0.1), int(w * 0.6), int(h * 0.7)
    else:
        x, y, bw, bh = max(boxes, key=lambda b: int(b[2]) * int(b[3]))
    crop = gray[max(0, y) : y + bh, max(0, x) : x + bw]
    if crop.size == 0:
        return None
    small = cv2.resize(crop, (16, 32), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    vec = np.zeros(512, dtype=np.float32)
    flat = small.flatten()
    vec[: flat.size] = flat
    norm = np.linalg.norm(vec)
    if norm == 0:
        return None
    return vec / norm


async def finalize_identity_from_sample_keys(
    identity_id: int,
    album_id: int,
    sample_keys: list[str],
) -> tuple[list[float] | None, str | None]:
    """Average a face descriptor from each sample. ArcFace when the model is present."""
    import cv2

    embeddings: list[np.ndarray] = []
    arcface = None
    try:
        from ..services.ai.face import get_face_intelligence

        arcface = get_face_intelligence()
    except Exception:
        arcface = None

    for key in sample_keys:
        try:
            data = storage_service.get_bytes(key)
        except Exception:
            continue
        nparr = np.frombuffer(data, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            continue
        if arcface is not None:
            try:
                faces = arcface.detect_and_embed(img)
                for face in faces:
                    if "embedding" in face:
                        embeddings.append(np.asarray(face["embedding"], dtype=np.float32))
                if faces:
                    continue
            except Exception:
                pass
        desc = _opencv_descriptor(img)
        if desc is not None:
            embeddings.append(desc)
    if not embeddings:
        return None, "No faces found in any sample image"
    avg = np.mean(embeddings, axis=0)
    norm = np.linalg.norm(avg)
    if norm:
        avg = avg / norm
    return avg.tolist(), None
