"""Rate an upload: sharpness, exposure, eyes, faces, perceptual hash, duplicates."""
from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageFilter, ImageOps


def dhash(im: Image.Image) -> int:
    gray = im.convert("L").resize((9, 8))
    px = list(gray.getdata())
    bits = 0
    for y in range(8):
        row = y * 9
        for x in range(8):
            bits = (bits << 1) | (1 if px[row + x] > px[row + x + 1] else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _sharpness(im: Image.Image) -> float:
    gray = im.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    hist = edges.histogram()
    total = sum(hist) or 1
    mean = sum(i * v for i, v in enumerate(hist)) / total
    var = sum(((i - mean) ** 2) * v for i, v in enumerate(hist)) / total
    return float(var)


def _exposure(im: Image.Image) -> float:
    gray = im.convert("L")
    hist = gray.histogram()
    total = sum(hist) or 1
    return sum(i * v for i, v in enumerate(hist)) / total


def judge(metrics: dict[str, Any]) -> dict[str, Any]:
    """Turn measured numbers into a keep/reject decision. Pure, so tests can drive it."""
    reasons: list[str] = []
    reject = False
    sharp = float(metrics.get("sharpness") or 0)
    exposure = float(metrics.get("exposure") or 0)
    eye = metrics.get("eye_open")
    faces = int(metrics.get("face_count") or 0)
    small = int(metrics.get("small_faces") or 0)
    if metrics.get("corrupt"):
        return {"quality": 0.0, "reject": True, "reasons": ["Could not read this file."], "keep": False}
    if metrics.get("unsupported"):
        reasons.append(str(metrics.get("unsupported")))
        reject = True
    if sharp < 40:
        reasons.append("Blurry")
        reject = True
    if exposure < 28:
        reasons.append("Underexposed")
        reject = True
    elif exposure > 235:
        reasons.append("Overexposed")
        reject = True
    if faces and eye is not None and float(eye) < 0.12:
        reasons.append("Eyes closed or blinking")
        reject = True
    if small:
        reasons.append("A face is too small to identify")
    if metrics.get("low_res"):
        reasons.append("Below 300 dpi at a print hole")
    quality = 0.15
    quality += min(0.45, sharp / 400)
    quality += 0.2 if 40 <= exposure <= 210 else 0
    if faces:
        quality += 0.15
    if eye is not None:
        quality += 0.1 * max(0.0, min(1.0, float(eye)))
    if reject:
        quality *= 0.25
    return {"quality": round(min(1.0, quality), 3), "reject": reject, "reasons": reasons, "keep": not reject}


def assess_bytes(data: bytes, *, filename: str = "") -> dict[str, Any]:
    name = filename.lower()
    if name.endswith((".heic", ".heif", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".dng")):
        return {**judge({"unsupported": "HEIC and camera RAW are not printed directly. Export a JPEG.", "corrupt": False}), "phash": None, "faces": [], "width": 0, "height": 0}
    if data[:12].find(b"ftypheic") != -1 or data[:4] in (b"II*\x00", b"MM\x00*"):
        return {**judge({"unsupported": "HEIC and camera RAW are not printed directly. Export a JPEG.", "corrupt": False}), "phash": None, "faces": [], "width": 0, "height": 0}
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return {**judge({"corrupt": True}), "phash": None, "faces": [], "width": 0, "height": 0}
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGB")
    sharp = _sharpness(im)
    exposure = _exposure(im)
    faces = _faces(im)
    small = sum(1 for f in faces if f["height"] < 32 / max(im.height, 1) or f["h_px"] < 32)
    eye = _eyes(im, faces)
    low_res = im.width < 1000 or im.height < 700
    metrics = {
        "sharpness": sharp,
        "exposure": exposure,
        "eye_open": eye,
        "face_count": len(faces),
        "small_faces": small,
        "low_res": low_res,
    }
    decision = judge(metrics)
    identity = _face_vectors(im)
    raw_boxes = [[f["x_px"], f["y_px"], f["w_px"], f["h_px"]] for f in faces]
    scene = analyze_scene(im, raw_boxes)
    return {
        **identity,
        **scene,
        **decision,
        "sharpness": round(sharp, 2),
        "exposure": round(exposure, 2),
        "eye_open": None if eye is None else round(eye, 3),
        "face_count": len(faces),
        "faces": [{k: v for k, v in f.items() if k != "h_px"} for f in faces],
        "face_boxes": [[f["x_px"], f["y_px"], f["w_px"], f["h_px"]] for f in faces],
        "width": im.width,
        "height": im.height,
        "phash": f"{dhash(im):016x}",
        "low_res": low_res,
        "orientation": "landscape" if im.width >= im.height else "portrait",
    }


def _face_vectors(im: Image.Image) -> dict[str, Any]:
    """ArcFace vectors of the faces, so the fill can tell who is in the photo (pixels only)."""
    try:
        import numpy as np

        from .face_identity import photo_faces

        record = photo_faces(np.array(im)[:, :, ::-1])
    except Exception:
        record = None
    return record or {}


def _faces(im: Image.Image) -> list[dict[str, Any]]:
    try:
        import numpy as np
        from .face_detect import face_boxes
    except Exception:
        return []
    arr = np.array(im)[:, :, ::-1]
    height, width = arr.shape[:2]
    found = []
    for x, y, w, h in face_boxes(arr):
        found.append(
            {
                "x": round(x / width, 4),
                "y": round(y / height, 4),
                "width": round(w / width, 4),
                "height": round(h / height, 4),
                "x_px": x,
                "y_px": y,
                "w_px": w,
                "h_px": h,
            }
        )
    return found


def _eyes(im: Image.Image, faces: list[dict[str, Any]]) -> float | None:
    if not faces:
        return None
    import numpy as np

    gray = np.asarray(im.convert("L"), dtype=np.int16)
    scores = []
    for face in faces:
        x, y, w, h = int(face["x_px"]), int(face["y_px"]), int(face["w_px"]), int(face["h_px"])
        x0, y0 = max(0, x + int(w * 0.2)), max(0, y + int(h * 0.28))
        x1, y1 = min(gray.shape[1], x + int(w * 0.8)), min(gray.shape[0], y + int(h * 0.55))
        eye = gray[y0:y1, x0:x1]
        if eye.shape[0] < 4 or eye.shape[1] < 4:
            continue
        # Vertical contrast in the eye band is high when the eye is open (same
        # measure as before, done with numpy instead of a Python pixel loop).
        flat = eye.reshape(-1)
        row = eye.shape[1]
        idx = np.arange(0, flat.size - row, 3)
        if idx.size:
            diffs = np.abs(flat[idx] - flat[idx + row])
            scores.append(min(1.0, float(diffs.mean()) / 28))
    if not scores:
        return None
    return sum(scores) / len(scores)


def group_duplicates(records: list[dict[str, Any]], *, max_distance: int = 8) -> None:
    """Mark near-duplicates. The highest quality record in a group stays active."""
    clusters: list[list[dict[str, Any]]] = []
    for rec in records:
        if rec.get("reject") or not rec.get("phash"):
            rec["duplicate_of"] = None
            continue
        value = int(rec["phash"], 16)
        placed = False
        for group in clusters:
            if hamming(value, int(group[0]["phash"], 16)) <= max_distance:
                group.append(rec)
                placed = True
                break
        if not placed:
            clusters.append([rec])
    for group in clusters:
        group.sort(key=lambda r: float(r.get("quality") or 0), reverse=True)
        keeper = group[0]
        keeper["duplicate_of"] = None
        keeper["cull"] = "active"
        for other in group[1:]:
            other["duplicate_of"] = keeper.get("id")
            other["cull"] = "culled"
            reasons = other.setdefault("reasons", [])
            note = "Near-duplicate of a sharper frame"
            if note not in reasons:
                reasons.append(note)


def analyze_scene(
    im: Image.Image,
    face_boxes: list[list[float] | tuple[float, float, float, float]] | None = None,
) -> dict[str, Any]:
    """Extract general visual sub-scene cues & compact color signature from pixels + faces.

    Purely visual (HSV fire/glow, architectural axis-aligned edges, shot-scale face
    geometry, and a 24-bin HSV histogram for per-sheet visual diversity). Never inspects
    filenames or IDs. Runs in ~5 ms per photo.
    """
    import cv2
    import numpy as np

    boxes = list(face_boxes or [])
    w_orig, h_orig = max(1, im.width), max(1, im.height)
    max_fh = max((float(b[3]) / h_orig for b in boxes), default=0.0)
    if len(boxes) >= 2:
        cxs = [(float(b[0]) + float(b[2]) / 2.0) / w_orig for b in boxes]
        face_span = max(cxs) - min(cxs)
    else:
        face_span = 0.0
    face_y_c = (
        sum((float(b[1]) + float(b[3]) / 2.0) / h_orig for b in boxes) / len(boxes)
        if boxes
        else 0.0
    )

    # Downscale to 320px wide for fast, consistent analysis.
    tw = 320
    th = max(1, int(round(tw * h_orig / w_orig)))
    small = im.convert("RGB").resize((tw, th), Image.Resampling.BILINEAR)
    rgb = np.asarray(small, dtype=np.uint8)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    # Lower 62% of frame: sacred fire / homam flame & amber glow.
    low = slice(int(th * 0.38), th)
    Hl, Sl, Vl = H[low], S[low], V[low]
    fire_mask = (Hl <= 28) & (Sl >= 135) & (Vl >= 200)
    flame_core = (Hl <= 26) & (Sl >= 165) & (Vl >= 225)
    fire_pct = float(fire_mask.mean() * 100.0) if Hl.size else 0.0
    flame_core_pct = float(flame_core.mean() * 100.0) if Hl.size else 0.0

    sat_mean = float(S.mean())
    warm_mask = ((H <= 30) | (H >= 145)) & (S >= 95) & (V >= 70)
    warm_pct = float(warm_mask.mean() * 100.0)

    # Top 40% of frame: open sky / cool blue.
    top = slice(0, max(1, int(th * 0.40)))
    Ht, St, Vt = H[top], S[top], V[top]
    sky_mask = (Ht >= 88) & (Ht <= 135) & (St >= 30) & (Vt >= 110)
    sky_pct = float(sky_mask.mean() * 100.0)

    # Green foliage across the frame.
    grn_mask = (H >= 35) & (H <= 85) & (S >= 45) & (V >= 45)
    grn_pct = float(grn_mask.mean() * 100.0)

    # Axis-aligned architectural edges (buildings/pillars/roofs vs curved floral drapes).
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gx = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3))
    mag = np.sqrt(gx * gx + gy * gy)
    strong = mag > 60.0
    strong_n = int(strong.sum())
    if strong_n > 0:
        edge_hv = float((((gx > 2.5 * gy) | (gy > 2.5 * gx)) & strong).sum() / strong_n)
    else:
        edge_hv = 0.0

    # Compact 24-bin normalized HSV signature for per-sheet visual diversity.
    h_hist = np.histogram(H, bins=16, range=(0, 180))[0].astype(np.float32)
    s_hist = np.histogram(S, bins=4, range=(0, 256))[0].astype(np.float32)
    v_hist = np.histogram(V, bins=4, range=(0, 256))[0].astype(np.float32)
    sig = np.concatenate([
        h_hist / (np.linalg.norm(h_hist) + 1e-6),
        s_hist / (np.linalg.norm(s_hist) + 1e-6),
        v_hist / (np.linalg.norm(v_hist) + 1e-6),
    ])
    sig = sig / (np.linalg.norm(sig) + 1e-6)
    visual_sig = [round(float(x), 4) for x in sig]

    # General semantic scene labels derived strictly from visual physics & face geometry.
    labels: list[str] = []
    n_faces = len(boxes)
    if n_faces == 0:
        if edge_hv >= 0.625:
            labels.extend(["venue", "building"])
        else:
            labels.extend(["mandap", "decor"])
    else:
        if flame_core_pct >= 2.0 and sat_mean >= 130.0:
            if n_faces >= 3:
                labels.extend(["saptapadi", "with fire", "fire", "ritual"])
            else:
                labels.extend(["fire", "ritual", "homam"])
        elif 2 <= n_faces <= 5 and fire_pct >= 2.5 and face_span >= 0.25 and max_fh < 0.18:
            labels.extend(["saptapadi", "with fire", "at fire"])
        elif n_faces == 2 and max_fh >= 0.22 and sky_pct < 2.0 and grn_pct < 3.0:
            labels.extend(["thaali", "close"])
        elif n_faces == 2 and max_fh <= 0.12 and face_y_c <= 0.25:
            labels.extend(["walking", "full body"])

    features = {
        "fire_pct": round(fire_pct, 2),
        "flame_core_pct": round(flame_core_pct, 2),
        "sat_mean": round(sat_mean, 1),
        "warm_pct": round(warm_pct, 1),
        "sky_pct": round(sky_pct, 1),
        "grn_pct": round(grn_pct, 1),
        "edge_hv": round(edge_hv, 3),
        "max_face_h": round(max_fh, 3),
        "face_span": round(face_span, 3),
        "face_y_c": round(face_y_c, 3),
    }
    return {
        "scene_features": features,
        "scene_labels": labels,
        "visual_sig": visual_sig,
    }


def analyze_scene_bytes(
    data: bytes,
    face_boxes: list[list[float] | tuple[float, float, float, float]] | None = None,
) -> dict[str, Any]:
    """Run analyze_scene() on raw image bytes (used to lazily backfill existing uploads)."""
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
        return analyze_scene(im, face_boxes)
    except Exception:
        return {"scene_features": {}, "scene_labels": [], "visual_sig": []}
