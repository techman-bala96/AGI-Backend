"""
XGBoost / LambdaMART-style ranking for slot–image matching.
Extracts a fixed-size feature vector per (image, slot_rule) and scores via a learned ranker.
When no model is trained/loaded, callers fall back to hybrid scoring.
"""
import os
import numpy as np
from typing import Optional, List, Any

# Feature dimension must be fixed for the model
NUM_FEATURES = 14


def extract_features(
    image: Any,
    rule: Any,
    identity_embeddings: dict,
    img_width: int = 1,
    img_height: int = 1,
) -> List[float]:
    """
    Build a fixed-size feature vector for (image, slot_rule) for ranking.
    Order: num_faces, avg_face_area_pct, quality_score, avg_smile, max_identity_sim,
           sharpness_norm, rule_min_faces, rule_max_faces, has_must_include,
           face_coverage, max_face_area_pct, num_must_include, rule_min_quality, 1.0.
    """
    # Normalize to avoid div by zero
    area = max(1, img_width * img_height)

    num_faces = len(image.faces) if image.faces else 0
    avg_face_area_pct = 0.0
    avg_smile = 0.0
    max_identity_sim = 0.0
    max_face_area_pct = 0.0

    if image.faces:
        areas = []
        for f in image.faces:
            bb = f.bounding_box
            if isinstance(bb, (list, tuple)) and len(bb) >= 4:
                w = abs(bb[2] - bb[0])
                h = abs(bb[3] - bb[1])
                a = w * h
                areas.append(a)
                pct = (a / area) * 100.0
                if pct > max_face_area_pct:
                    max_face_area_pct = pct
            else:
                areas.append(0.0)
        avg_face_area_pct = (sum(areas) / len(areas)) / area * 100.0 if areas else 0.0
        avg_smile = float(np.mean([f.smile_score or 0.0 for f in image.faces]))
        must_include = getattr(rule, "must_include", None) or []
        if must_include and identity_embeddings:
            face_embs = [np.asarray(f.embedding) for f in image.faces]
            for ident_id in must_include:
                cen = identity_embeddings.get(ident_id)
                if cen is not None:
                    cen = np.asarray(cen)
                    sims = [float(np.dot(e, cen)) for e in face_embs]
                    max_identity_sim = max(max_identity_sim, max(sims) if sims else 0.0)

    quality_score = float(image.quality_score or 0.0)
    sharpness = 0.0
    if image.technical_metadata and "sharpness" in image.technical_metadata:
        sharpness = min(1.0, float(image.technical_metadata["sharpness"]) / 1000.0)

    rule_min_faces = int(getattr(rule, "min_faces", 0) or 0)
    rule_max_faces = int(getattr(rule, "max_faces", 0) or 0)  # 0 = no max
    has_must_include = 1.0 if (getattr(rule, "must_include", None) and len(rule.must_include) > 0) else 0.0
    num_must_include = len(getattr(rule, "must_include", None) or [])
    rule_min_quality = float(getattr(rule, "min_quality_score", 0.0) or 0.0)

    face_coverage = min(1.0, avg_face_area_pct / 30.0)  # cap

    return [
        float(num_faces),
        avg_face_area_pct,
        quality_score,
        avg_smile,
        max_identity_sim,
        sharpness,
        float(rule_min_faces),
        float(rule_max_faces),
        has_must_include,
        face_coverage,
        max_face_area_pct,
        float(num_must_include),
        rule_min_quality,
        1.0,  # bias
    ]


class SlotImageRanker:
    """
    Learned ranker for (image, slot) pairs. Uses XGBoost regressor trained to
    approximate preference (e.g. LambdaMART-style targets from human labels).
    When model path is not set or file missing, predict returns None and callers use hybrid score.
    """

    def __init__(self, model_path: Optional[str] = None):
        self.model_path = model_path or os.environ.get("RANKING_MODEL_PATH", "")
        self._model = None
        self._load()

    def _load(self) -> None:
        if not self.model_path or not os.path.isfile(self.model_path):
            self._model = None
            return
        try:
            import xgboost as xgb
            self._model = xgb.Booster()
            self._model.load_model(self.model_path)
        except Exception:
            self._model = None

    def predict(self, features: List[float]) -> Optional[float]:
        """Return rank score for one candidate, or None if no model."""
        if self._model is None:
            return None
        try:
            import xgboost as xgb
            arr = np.array([features], dtype=np.float32)
            dmat = xgb.DMatrix(arr)
            return float(self._model.predict(dmat)[0])
        except Exception:
            return None

    def rank_scores(self, list_of_features: List[List[float]]) -> Optional[List[float]]:
        """Return list of scores for many candidates, or None if no model."""
        if self._model is None or not list_of_features:
            return None
        try:
            import xgboost as xgb
            arr = np.array(list_of_features, dtype=np.float32)
            dmat = xgb.DMatrix(arr)
            return [float(s) for s in self._model.predict(dmat)]
        except Exception:
            return None


# Singleton used by matching
_ranker: Optional[SlotImageRanker] = None


def get_ranker() -> SlotImageRanker:
    global _ranker
    if _ranker is None:
        _ranker = SlotImageRanker()
    return _ranker
