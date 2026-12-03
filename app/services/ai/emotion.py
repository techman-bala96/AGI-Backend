"""
Emotion/smile/eye-open scoring using MediaPipe Tasks Face Landmarker (works with current mediapipe).
"""
import os
import cv2
import numpy as np

# Optional: try Tasks API (mediapipe >= 0.10.12); fallback to legacy solutions (mediapipe 0.10.11)
_emotion_impl = None


def _get_face_landmarker_model_path():
    path = os.environ.get("FACE_LANDMARKER_MODEL_PATH", "").strip()
    if path and os.path.isfile(path):
        return path
    cache_dir = os.path.join(os.path.expanduser("~"), ".cache", "mediapipe")
    os.makedirs(cache_dir, exist_ok=True)
    default_path = os.path.join(cache_dir, "face_landmarker.task")
    if os.path.isfile(default_path):
        return default_path
    try:
        import urllib.request
        url = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
        urllib.request.urlretrieve(url, default_path)
        return default_path
    except Exception:
        return None


def _has_tasks_api():
    try:
        import mediapipe as mp
        return hasattr(mp, "tasks") and hasattr(mp.tasks, "vision")
    except Exception:
        return False


def _create_emotion_tasks():
    """MediaPipe Tasks API (Face Landmarker)."""
    import mediapipe as mp

    model_path = _get_face_landmarker_model_path()
    if not model_path:
        return None
    BaseOptions = mp.tasks.BaseOptions
    FaceLandmarker = mp.tasks.vision.FaceLandmarker
    FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode
    options = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.IMAGE,
        num_faces=10,
        min_face_detection_confidence=0.5,
        output_face_blendshapes=True,
    )
    return FaceLandmarker.create_from_options(options)


def _create_emotion_legacy():
    """Legacy mp.solutions.face_mesh (mediapipe 0.10.11)."""
    try:
        import mediapipe as mp
        if not hasattr(mp, "solutions") or not hasattr(mp.solutions, "face_mesh"):
            return None
        face_mesh = mp.solutions.face_mesh.FaceMesh(
            static_image_mode=True,
            max_num_faces=10,
            refine_landmarks=True,
            min_detection_confidence=0.5,
        )
        return ("legacy", face_mesh)
    except Exception:
        return None


class EmotionScoring:
    def __init__(self):
        self._landmarker = None
        self._legacy = None
        if _has_tasks_api():
            self._landmarker = _create_emotion_tasks()
        if self._landmarker is None:
            self._legacy = _create_emotion_legacy()

    def _process_tasks(self, image_bgr):
        import mediapipe as mp
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        return self._landmarker.detect(mp_image)

    def _process_legacy(self, image_bgr):
        _, face_mesh = self._legacy
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        return face_mesh.process(rgb)

    def _get_face_landmarks_list(self, image_bgr):
        if self._landmarker is not None:
            result = self._process_tasks(image_bgr)
            if result.face_landmarks:
                return result.face_landmarks, result.face_blendshapes if hasattr(result, "face_blendshapes") and result.face_blendshapes else None
            return [], None
        if self._legacy is not None:
            results = self._process_legacy(image_bgr)
            if results.multi_face_landmarks:
                return [fl.landmark for fl in results.multi_face_landmarks], None
            return [], None
        return [], None

    def detect_smile(self, image_bgr):
        if self._landmarker is None and self._legacy is None:
            from .yunet_faces import detect_faces

            return [face["smile"] for face in detect_faces(image_bgr)]
        face_landmarks_list, face_blendshapes_list = self._get_face_landmarks_list(image_bgr)
        if not face_landmarks_list:
            return []
        smile_scores = []
        for i, face_landmarks in enumerate(face_landmarks_list):
            # Prefer blendshape if available (Tasks API): e.g. mouthSmileLeft, mouthSmileRight
            if face_blendshapes_list and i < len(face_blendshapes_list):
                bl = face_blendshapes_list[i]
                score = 0.0
                for bs in (bl or []):
                    name = getattr(bs, "category_name", None)
                    if name and "mile" in name.lower():
                        v = getattr(bs, "score", None)
                        if v is not None:
                            score = max(score, float(v))
                if score > 0:
                    smile_scores.append(min(1.0, float(score)))
                    continue
            # Landmark-based (legacy or fallback). Indices: mouth 61, 291, 13, 14 (468 mesh); 478 may differ
            try:
                n = len(face_landmarks)
                idx = [61, 291, 13, 14]
                if all(j < n for j in idx):
                    def lm(j):
                        p = face_landmarks[j]
                        return (getattr(p, "x", p[0]), getattr(p, "y", p[1]))
                    left = lm(61)
                    right = lm(291)
                    upper = lm(13)
                    lower = lm(14)
                    width = np.sqrt((left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2)
                    lip_gap = np.sqrt((upper[0] - lower[0]) ** 2 + (upper[1] - lower[1]) ** 2)
                    smile_scores.append(min(1.0, (width * 3.5) + (lip_gap * 2.0)))
                else:
                    smile_scores.append(0.5)
            except (IndexError, KeyError, TypeError):
                smile_scores.append(0.5)
        return smile_scores

    def detect_eye_open(self, image_bgr):
        if self._landmarker is None and self._legacy is None:
            from .yunet_faces import detect_faces

            return [face["eye_open"] for face in detect_faces(image_bgr)]
        face_landmarks_list, _ = self._get_face_landmarks_list(image_bgr)
        if not face_landmarks_list:
            return []
        scores = []
        # EAR indices (468 face mesh): left 33,160,158,133,153,144; right 362,385,387,263,373,380
        left_inds = [33, 160, 158, 133, 153, 144]
        right_inds = [362, 385, 387, 263, 373, 380]
        for face_landmarks in face_landmarks_list:
            try:
                n = len(face_landmarks)
                def pt(i):
                    p = face_landmarks[i] if i < n else None
                    if p is None:
                        return (0.0, 0.0)
                    return (getattr(p, "x", p[0]), getattr(p, "y", p[1]))
                def ear(inds):
                    if any(i >= n for i in inds):
                        return 0.0
                    pts = [pt(i) for i in inds]
                    v1 = np.sqrt((pts[1][0] - pts[5][0]) ** 2 + (pts[1][1] - pts[5][1]) ** 2)
                    v2 = np.sqrt((pts[2][0] - pts[4][0]) ** 2 + (pts[2][1] - pts[4][1]) ** 2)
                    h = np.sqrt((pts[0][0] - pts[3][0]) ** 2 + (pts[0][1] - pts[3][1]) ** 2)
                    return (v1 + v2) / (2.0 * h) if h > 1e-6 else 0.0
                left_ear = ear(left_inds)
                right_ear = ear(right_inds)
                open_score = min(1.0, max(0.0, (left_ear + right_ear - 0.1) / 0.25))
                scores.append(float(open_score))
            except (IndexError, KeyError, TypeError):
                scores.append(0.5)
        return scores


# Lazy singleton: create on first use so model download doesn't block import
_emotion_scoring_instance = None


def _get_emotion_scoring():
    global _emotion_scoring_instance
    if _emotion_scoring_instance is None:
        _emotion_scoring_instance = EmotionScoring()
    return _emotion_scoring_instance


# For backward compatibility: attribute that creates on first access
class _EmotionScoringProxy:
    def __getattr__(self, name):
        return getattr(_get_emotion_scoring(), name)


emotion_scoring = _EmotionScoringProxy()
