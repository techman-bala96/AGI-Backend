"""Synchronous photo checks used when the analysis worker is not running.

Exact duplicates, blur, and frames too dark to judge eyes are decided from the
file bytes. A face model is not required, and this does not invent a blink.
"""
from __future__ import annotations

import hashlib
import io

from PIL import Image
import numpy as np


def assess_photo(data: bytes, prior_hashes: set[str]) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    reasons: list[str] = []
    cull: str | None = None
    width = height = None
    score = 0.85
    if digest in prior_hashes:
        reasons.append("This file is a duplicate of a photo already in the album.")
        cull = "culled"
        score = 0.0
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        width, height = image.size
        gray = np.asarray(image.convert("L").resize((128, 128)), dtype=np.float32)
        lap = (
            -4 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
        )
        sharpness = float(lap.var())
        mean = float(gray.mean())
    except Exception:
        reasons.append("This file is not a readable photograph.")
        return {
            "sha256": digest,
            "width": width,
            "height": height,
            "quality_score": 0.0,
            "cull_status": "rejected",
            "reasons": reasons,
        }
    if cull != "culled" and sharpness < 18:
        reasons.append("This photo is too blurry to print.")
        cull = "rejected"
        score = min(score, 0.2)
    elif sharpness < 40:
        score = min(score, 0.55)
    if mean < 28:
        reasons.append("This photo is too dark to tell whether eyes are open.")
        if cull != "culled":
            cull = "rejected"
        score = min(score, 0.25)
    pixels = (width or 0) * (height or 0)
    if pixels >= 15_000_000 or len(data) >= 8_000_000:
        reasons.append("This file is large. The original is stored and the album uses a lighter preview.")
    return {
        "sha256": digest,
        "width": width,
        "height": height,
        "quality_score": score,
        "cull_status": cull,
        "reasons": reasons,
    }
