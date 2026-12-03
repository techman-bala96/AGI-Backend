"""Check a placed slot image. Export fails when a face is cut or the count is wrong."""
from __future__ import annotations

import io

from PIL import Image


def audit_placed_slot(
    jpeg: bytes,
    *,
    shot: str,
    min_faces: int,
    max_faces: int,
    mask_points: list | None = None,
    fold_u: float | None = None,
) -> list[str]:
    """Return problems. Empty means the crop kept the people whole."""
    from .face_detect import detect_faces

    problems: list[str] = []
    try:
        image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    except Exception:
        return ["placed photo could not be read"]
    width, height = image.size
    if width < 20 or height < 20:
        return ["placed photo is too small to judge"]
    faces = detect_faces(jpeg)
    # Flowers and jewellery confuse the detector. Judge the faces that sit fully inside the frame.
    interior = [
        face for face in faces
        if face["height"] >= 0.09
        and face["x"] > 0.03
        and face["y"] > 0.03
        and face["x"] + face["width"] < 0.97
        and face["y"] + face["height"] < 0.97
    ]
    subjects = interior or [face for face in faces if face["height"] >= 0.09]
    for face in subjects[:2]:
        x, y, w, h = face["x"], face["y"], face["width"], face["height"]
        if x < 0.03 or y < 0.04 or x + w > 0.97 or y + h > 0.96:
            problems.append("a face is cut by the slot edge or has no headroom")
            break
        if h < 0.08 and shot in ("portrait", "couple"):
            problems.append("the face is a sliver, not the subject of this slot")
            break
        if y - 0.5 * h < 0.03:
            problems.append("the hair is cut by the frame")
            break
        if x - 0.08 * w < 0.015 or x + w + 0.08 * w > 0.985:
            problems.append("an ear is cut by the frame")
            break
    if fold_u is not None:
        for face in subjects[:2]:
            centre = face["x"] + face["width"] / 2
            if abs(centre - fold_u) <= 0.08:
                problems.append("a face sits on the fold")
                break
    count = len(subjects)
    if shot == "portrait" and count < 1:
        problems.append(f"portrait slot shows {count} faces, expected 1")
    elif shot == "couple" and count < 2:
        problems.append(f"couple slot shows {count} faces, expected 2")
    elif shot in ("family", "group") and count < max(2, min_faces):
        problems.append(f"{shot} slot shows {count} faces")
    elif min_faces and count < min_faces and shot not in ("portrait", "couple", "family", "group"):
        problems.append(f"slot shows {count} faces, at least {min_faces} required")
    if mask_points and len(mask_points) >= 3 and subjects:
        from .slot_mask import body_points, point_in_polygon

        polygon = [(float(p[0]), float(p[1])) for p in mask_points]
        for face in subjects:
            box = (face["x"] * width, face["y"] * height, face["width"] * width, face["height"] * height)
            for px, py in body_points(box, width, height):
                if not point_in_polygon(px / width, py / height, polygon, margin=0.03):
                    problems.append("a head or hand falls outside the visible mask")
                    return problems
    return problems
