"""Pose: 33 body keypoints for full-body vs close-up. Uses MediaPipe Tasks or legacy solutions."""
import os
import cv2
import numpy as np

_pose_landmarker = None
_pose_legacy = None


def _get_pose_model_path():
    path = os.environ.get("POSE_LANDMARKER_MODEL_PATH", "").strip()
    if path and os.path.isfile(path):
        return path
    cache_dir = os.path.join(os.path.expanduser("~"), ".cache", "mediapipe")
    os.makedirs(cache_dir, exist_ok=True)
    default_path = os.path.join(cache_dir, "pose_landmarker_lite.task")
    if os.path.isfile(default_path):
        return default_path
    try:
        import urllib.request
        url = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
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


def _get_pose():
    global _pose_landmarker, _pose_legacy
    if _pose_landmarker is not None:
        return ("tasks", _pose_landmarker)
    if _pose_legacy is not None:
        return ("legacy", _pose_legacy)
    if _has_tasks_api():
        try:
            import mediapipe as mp
            model_path = _get_pose_model_path()
            if model_path:
                BaseOptions = mp.tasks.BaseOptions
                PoseLandmarker = mp.tasks.vision.PoseLandmarker
                PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
                VisionRunningMode = mp.tasks.vision.RunningMode
                options = PoseLandmarkerOptions(
                    base_options=BaseOptions(model_asset_path=model_path),
                    running_mode=VisionRunningMode.IMAGE,
                    min_pose_detection_confidence=0.5,
                )
                _pose_landmarker = PoseLandmarker.create_from_options(options)
                return ("tasks", _pose_landmarker)
        except Exception:
            pass
    try:
        import mediapipe as mp
        if hasattr(mp, "solutions") and hasattr(mp.solutions, "pose"):
            _pose_legacy = mp.solutions.pose.Pose(
                static_image_mode=True,
                model_complexity=1,
                min_detection_confidence=0.5,
            )
            return ("legacy", _pose_legacy)
    except Exception:
        pass
    return (None, None)


def detect_pose(image_bgr: np.ndarray) -> dict | None:
    """Returns pose keypoints (33) and classification: full_body, half_body, close_up, none."""
    try:
        mode, pose = _get_pose()
        if pose is None:
            return {"classification": "none", "landmarks": None}
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        h, w = image_bgr.shape[:2]

        if mode == "tasks":
            import mediapipe as mp
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = pose.detect(mp_image)
            if not result.pose_landmarks or len(result.pose_landmarks) == 0:
                return {"classification": "none", "landmarks": None}
            pose_landmarks = result.pose_landmarks[0]
            landmarks = []
            for lm in pose_landmarks:
                landmarks.append({
                    "x": getattr(lm, "x", lm[0]) if hasattr(lm, "x") else lm[0],
                    "y": getattr(lm, "y", lm[1]) if hasattr(lm, "y") else lm[1],
                    "z": getattr(lm, "z", lm[2]) if hasattr(lm, "z") else lm[2],
                    "visibility": 1.0,
                })
        else:
            results = pose.process(rgb)
            if not results.pose_landmarks:
                return {"classification": "none", "landmarks": None}
            landmarks = []
            for lm in results.pose_landmarks.landmark:
                landmarks.append({
                    "x": lm.x, "y": lm.y, "z": lm.z,
                    "visibility": getattr(lm, "visibility", 1.0),
                })

        ys = [lm["y"] for lm in landmarks if lm.get("visibility", 1) > 0.3]
        if not ys:
            return {"classification": "none", "landmarks": landmarks}
        y_span = max(ys) - min(ys)
        if y_span > 0.6:
            classification = "full_body"
        elif y_span > 0.35:
            classification = "half_body"
        else:
            classification = "close_up"
        return {"classification": classification, "landmarks": landmarks}
    except Exception:
        return None
