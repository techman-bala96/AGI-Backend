"""
TN/India event scene scoring for slot briefs.

Uses instruction/scene_type keywords + detected objects + optional technical_metadata
scene tags. No GPU required at match time.
"""
from __future__ import annotations

from typing import Any

# scene_type → keywords that may appear in object labels / metadata / filenames
SCENE_OBJECT_HINTS: dict[str, list[str]] = {
    "entrance": ["entrance", "door", "arch", "decor", "garland", "gate", "welcome"],
    "stage": ["stage", "microphone", "dais", "dias", "backdrop", "mandap"],
    "cake": ["cake", "knife", "dessert"],
    "thaali": ["thaali", "necklace", "ritual", "fire", "homam"],
    "nalangu": ["nalangu", "game", "turmeric"],
    "oonjal": ["oonjal", "swing", "jhoola"],
    "family_group": ["person", "people", "group"],
    "couple": ["person", "people"],
    "ring": ["ring", "box", "jewelry"],
    "blessing": ["person", "people", "ritual"],
    "guest_line": ["person", "people", "handshake"],
    "getting_ready": ["mirror", "makeup", "jewelry", "saree"],
    "decor": ["decor", "flower", "light", "lantern"],
    "first_dance": ["dance", "stage"],
}

CHAPTER_SCENE_BONUS: dict[str, list[str]] = {
    "reception": ["entrance", "stage", "cake", "guest_line", "couple", "decor"],
    "muhurtham": ["thaali", "oonjal", "nalangu", "family_group", "couple", "getting_ready", "blessing"],
    "engagement": ["ring", "family_group", "couple", "blessing"],
    "birthday": ["cake", "stage", "family_group"],
    "baby_shower": ["family_group", "cake", "blessing"],
}


def _labels_from_image(image: Any) -> set[str]:
    labels: set[str] = set()
    if getattr(image, "objects", None):
        for o in image.objects:
            if o.label:
                labels.add(str(o.label).strip().lower())
    meta = getattr(image, "technical_metadata", None) or {}
    for key in ("scene_tags", "scene_labels", "tags"):
        val = meta.get(key)
        if isinstance(val, list):
            labels.update(str(x).strip().lower() for x in val if x)
        elif isinstance(val, str) and val:
            labels.add(val.strip().lower())
    fname = (getattr(image, "filename", None) or "").lower()
    if fname:
        labels.add(fname)
    return labels


def scene_relevance_score(
    image: Any,
    *,
    scene_type: str | None,
    chapter: str | None = None,
    required_objects: list[str] | None = None,
    instruction_text: str | None = None,
) -> float:
    """
    Return 0..1 scene relevance. Soft signal — never hard-fails matching alone.
    """
    labels = _labels_from_image(image)
    score = 0.0
    hits = 0
    wanted: list[str] = []
    if scene_type:
        wanted.extend(SCENE_OBJECT_HINTS.get(scene_type.strip().lower(), [scene_type.lower()]))
        wanted.append(scene_type.lower())
    if required_objects:
        wanted.extend(str(x).lower() for x in required_objects)
    if instruction_text:
        lower = instruction_text.lower()
        for scene, kws in SCENE_OBJECT_HINTS.items():
            if scene in lower or any(k in lower for k in kws[:2]):
                wanted.extend(kws)
    # Deduplicate
    seen = set()
    uniq = []
    for w in wanted:
        if w and w not in seen:
            seen.add(w)
            uniq.append(w)
    if not uniq:
        return 0.35  # neutral when no scene brief
    for w in uniq:
        if any(w in lab or lab in w for lab in labels):
            hits += 1
    if uniq:
        score = min(1.0, hits / max(2, min(len(uniq), 4)))
    if chapter and scene_type:
        preferred = CHAPTER_SCENE_BONUS.get(chapter.strip().lower(), [])
        if scene_type.strip().lower() in preferred and hits > 0:
            score = min(1.0, score + 0.15)
    return score


def has_defect(image: Any, *, min_quality: float = 0.15) -> bool:
    """
    Hard defect gate: culled, very low quality, all eyes closed, severe blur.
    """
    if getattr(image, "cull_status", None) == "culled":
        return True
    q = float(getattr(image, "quality_score", 0) or 0)
    if q < min_quality:
        return True
    meta = getattr(image, "technical_metadata", None) or {}
    sharpness = meta.get("sharpness")
    if sharpness is not None:
        try:
            if float(sharpness) < 40:
                return True
        except (TypeError, ValueError):
            pass
    faces = getattr(image, "faces", None) or []
    if faces:
        eye_scores = [f.eye_open_score for f in faces if f.eye_open_score is not None]
        if eye_scores and all(s < 0.2 for s in eye_scores):
            return True
    return False
