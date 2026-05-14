import cv2
import numpy as np
from insightface.app import FaceAnalysis
import onnxruntime as ort
from pathlib import Path
import ctypes

class FaceIntelligence:
    def __init__(self, name='buffalo_l', providers=['CUDAExecutionProvider', 'CPUExecutionProvider']):
        print(f"Initializing FaceIntelligence (Buffalo_L - ArcFace r100/r200)...")
        # Only request providers that are actually available in this environment.
        available_providers = set(ort.get_available_providers())
        selected_providers = [p for p in providers if p in available_providers]

        # Some Windows setups report CUDA provider as available even when required CUDA DLLs are missing.
        # Pre-check DLL loadability to avoid noisy runtime provider errors during model initialization.
        if 'CUDAExecutionProvider' in selected_providers:
            cuda_dll = Path(ort.__file__).resolve().parent / "capi" / "onnxruntime_providers_cuda.dll"
            try:
                ctypes.WinDLL(str(cuda_dll))
            except OSError:
                selected_providers = [p for p in selected_providers if p != 'CUDAExecutionProvider']

        if not selected_providers:
            selected_providers = ['CPUExecutionProvider']
        self.app = FaceAnalysis(name=name, providers=selected_providers)
        # Using 640x640 for detection size as a balanced default for high accuracy
        self.app.prepare(ctx_id=0, det_size=(640, 640))
        print("FaceIntelligence initialized successfully.")

    def detect_and_embed(self, image_bgr):
        faces = self.app.get(image_bgr)
        results = []
        for face in faces:
            results.append({
                "bbox": face.bbox.tolist(),
                "embedding": face.embedding.tolist(),
                "landmark": face.landmark_2d_106.tolist() if hasattr(face, 'landmark_2d_106') else None,
                "gender": face.gender,
                "age": face.age,
                "score": float(face.det_score)
            })
        return results

face_intelligence = FaceIntelligence()
