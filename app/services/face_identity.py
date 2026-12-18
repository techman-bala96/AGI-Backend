"""Who is in each photo: face embeddings compared with the registered people.

Faces are found with the YuNet detector already in this repo, aligned on their
five landmarks to the standard 112 x 112 face template, and turned into a
512-number ArcFace identity vector (ResNet-50, run through OpenCV's DNN module,
no extra Python packages). Two faces of the same person have a high cosine
similarity; strangers sit near zero.

Only pixels are used. File names are never read.

The ArcFace weights (w600k_r50.onnx, 166 MB) are not stored in git. They are
looked up in this order: the AGI_FACE_MODEL environment variable,
app/static/models/w600k_r50.onnx, then ~/.insightface/models/buffalo_l/.
Without the file every call returns no embeddings and the fill falls back to
treating faces as unregistered, exactly as before.
"""
from __future__ import annotations

import os
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

MODEL_VERSION = "arcface-r50-yunet-v1"
# Cosine similarity at or above this is the same person (ArcFace R50 on aligned crops).
MATCH_THRESHOLD = 0.33
# A face must beat the next registered person by this much, so look-alikes stay unassigned.
MARGIN = 0.03
# Ranking bonus for the main people of the event (bride, groom, ...) in a near-tie.
MAIN_PRIOR = 0.05
# Faces are found on a copy no longer than this; landmarks are scaled back to the full photo.
_DETECT_EDGE = 1280
# Small background faces cannot be identified reliably and cost time.
_MIN_FACE_PX = 28
_MAX_FACES = 12

_YUNET = Path(__file__).resolve().parent.parent / "static" / "models" / "face_detection_yunet_2023mar.onnx"
_TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float32,
)
_det_lock = threading.Lock()
_rec_lock = threading.Lock()


def model_path() -> Path | None:
    candidates = []
    env = os.environ.get("AGI_FACE_MODEL")
    if env:
        candidates.append(Path(env))
    candidates.append(Path(__file__).resolve().parent.parent / "static" / "models" / "w600k_r50.onnx")
    candidates.append(Path.home() / ".insightface" / "models" / "buffalo_l" / "w600k_r50.onnx")
    for path in candidates:
        if path.is_file():
            return path
    return None


@lru_cache(maxsize=1)
def _detector():
    import cv2

    if not hasattr(cv2, "FaceDetectorYN") or not _YUNET.is_file():
        return None
    return cv2.FaceDetectorYN.create(str(_YUNET), "", (320, 320), 0.7, 0.3, 5000)


@lru_cache(maxsize=1)
def _recognizer():
    import cv2

    path = model_path()
    if path is None:
        return None
    net = cv2.dnn.readNetFromONNX(str(path))
    return net


def available() -> bool:
    return _detector() is not None and _recognizer() is not None


def _detect(img: np.ndarray) -> list[np.ndarray]:
    """YuNet rows (box, 5 landmarks, score) in full-photo pixels, largest faces first."""
    import cv2

    det = _detector()
    if det is None:
        return []
    height, width = img.shape[:2]
    scale = min(1.0, _DETECT_EDGE / max(width, height, 1))
    small = img if scale >= 1.0 else cv2.resize(img, (max(1, int(width * scale)), max(1, int(height * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    with _det_lock:
        det.setInputSize((sw, sh))
        _ok, faces = det.detect(small)
    if faces is None:
        return []
    rows = []
    for row in faces:
        row = row.astype(np.float32).copy()
        row[:14] /= scale
        if min(row[2], row[3]) < _MIN_FACE_PX:
            continue
        rows.append(row)
    rows.sort(key=lambda r: -float(r[2] * r[3]))
    return rows[:_MAX_FACES]


def _align(img: np.ndarray, row: np.ndarray) -> np.ndarray | None:
    import cv2

    points = row[4:14].reshape(5, 2).astype(np.float32)
    matrix, _ = cv2.estimateAffinePartial2D(points, _TEMPLATE, method=cv2.LMEDS)
    if matrix is None:
        return None
    return cv2.warpAffine(img, matrix, (112, 112), borderValue=0.0)


def _embed(crops: list[np.ndarray]) -> list[np.ndarray]:
    import cv2

    net = _recognizer()
    if net is None or not crops:
        return []
    blob = cv2.dnn.blobFromImages(crops, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
    with _rec_lock:
        net.setInput(blob)
        out = net.forward()
    vectors = []
    for vec in np.asarray(out, dtype=np.float32).reshape(len(crops), -1):
        norm = float(np.linalg.norm(vec)) or 1.0
        vectors.append(vec / norm)
    return vectors


def faces_with_embeddings(img: np.ndarray) -> list[dict]:
    """Every identifiable face in a BGR photo: box in pixels, detector score and a unit vector."""
    if not available():
        return []
    rows = _detect(img)
    crops, kept = [], []
    for row in rows:
        crop = _align(img, row)
        if crop is not None:
            crops.append(crop)
            kept.append(row)
    vectors = _embed(crops)
    return [
        {
            "box": [round(float(r[0]), 1), round(float(r[1]), 1), round(float(r[2]), 1), round(float(r[3]), 1)],
            "score": round(float(r[14]), 3),
            "embedding": v,
        }
        for r, v in zip(kept, vectors)
    ]


def _pack(vec: np.ndarray) -> str:
    """512 floats as base64 float16 (1 KB) so photo metadata stays small."""
    import base64

    return base64.b64encode(np.asarray(vec, dtype=np.float16).tobytes()).decode("ascii")


def unpack(text: str) -> np.ndarray | None:
    import base64

    try:
        vec = np.frombuffer(base64.b64decode(text), dtype=np.float16).astype(np.float32)
    except Exception:
        return None
    return vec if vec.size == 512 else None


def photo_faces(img_bgr: np.ndarray, *, max_edge: int = 1600) -> dict | None:
    """Face vectors for one photo, ready to store in its metadata. None when the model is missing."""
    import cv2

    if not available():
        return None
    height, width = img_bgr.shape[:2]
    if max(height, width) > max_edge:
        scale = max_edge / max(height, width)
        img_bgr = cv2.resize(img_bgr, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)
        height, width = img_bgr.shape[:2]
    faces = []
    for face in faces_with_embeddings(img_bgr):
        x, y, w, h = face["box"]
        faces.append(
            {
                "box": [round(x / width, 4), round(y / height, 4), round(w / width, 4), round(h / height, 4)],
                "score": face["score"],
                "v": _pack(face["embedding"]),
            }
        )
    return {"face_model": MODEL_VERSION, "face_vectors": faces}


def photo_faces_bytes(data: bytes) -> dict | None:
    import cv2

    if not available():
        return None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"face_model": MODEL_VERSION, "face_vectors": []}
    return photo_faces(img)


def stored_faces(meta: dict) -> list[dict] | None:
    """Unpacked faces from photo metadata, or None when they were made by another model."""
    if (meta or {}).get("face_model") != MODEL_VERSION:
        return None
    out = []
    for face in meta.get("face_vectors") or []:
        vec = unpack(face.get("v") or "")
        if vec is not None:
            out.append({"box": face.get("box"), "embedding": vec})
    return out


def identity_vector(images_bgr: list[np.ndarray]) -> np.ndarray | None:
    """One vector for a registered person: the largest face in each sample photo, averaged."""
    vectors = []
    for img in images_bgr:
        faces = faces_with_embeddings(img)
        if faces:
            vectors.append(faces[0]["embedding"])  # largest face first
    if not vectors:
        return None
    avg = np.mean(vectors, axis=0)
    norm = float(np.linalg.norm(avg)) or 1.0
    return avg / norm


def identity_vector_from_bytes(samples: list[bytes]) -> np.ndarray | None:
    import cv2

    images = []
    for data in samples:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            images.append(img)
    return identity_vector(images) if images else None


def match_faces(
    faces: list[dict],
    people: dict[str, list[float] | np.ndarray],
    *,
    threshold: float = MATCH_THRESHOLD,
    margin: float = MARGIN,
    priors: dict[str, float] | None = None,
) -> dict:
    """Name the registered people in one photo.

    A face is given only to the registered person it resembles most, when that
    similarity clears the threshold and beats the runner-up person by the margin
    (look-alikes stay unknown instead of being guessed). When two faces resemble
    the same person, the closer one wins. Returns matched ids, the similarity per
    id and how many faces stayed unknown.

    priors adds a small bonus to some people when ranking (not to the threshold):
    the couple appear in most wedding photos, so a near-tie with a guest goes to them.
    """
    ids = [pid for pid, vec in people.items() if vec is not None and len(vec) == 512]
    if not faces or not ids:
        return {"ids": [], "scores": {}, "unknown": len(faces or [])}
    known = np.asarray([people[i] for i in ids], dtype=np.float32)
    known /= np.linalg.norm(known, axis=1, keepdims=True) + 1e-9
    found = np.asarray([f["embedding"] for f in faces], dtype=np.float32)
    found /= np.linalg.norm(found, axis=1, keepdims=True) + 1e-9
    sims = found @ known.T  # faces x people
    bonus = np.asarray([float((priors or {}).get(i, 0.0)) for i in ids], dtype=np.float32)
    pairs = []
    for fi in range(sims.shape[0]):
        row = sims[fi]
        ranked = row + bonus
        order = np.argsort(-ranked)
        best = float(ranked[order[0]])
        second = float(ranked[order[1]]) if len(order) > 1 else -1.0
        if float(row[order[0]]) >= threshold and best - second >= margin:
            pairs.append((float(row[order[0]]), fi, int(order[0])))
    pairs.sort(reverse=True)
    used_f, used_p, scores = set(), set(), {}
    for score, fi, pi in pairs:
        if fi in used_f or pi in used_p:
            continue
        used_f.add(fi)
        used_p.add(pi)
        scores[ids[pi]] = round(score, 3)
    return {"ids": list(scores), "scores": scores, "unknown": len(faces) - len(used_f)}
