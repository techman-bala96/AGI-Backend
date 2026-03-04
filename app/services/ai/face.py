import cv2
import numpy as np
from insightface.app import FaceAnalysis
import onnxruntime as ort

class FaceIntelligence:
    def __init__(self, name='buffalo_l', providers=['CUDAExecutionProvider', 'CPUExecutionProvider']):
        print(f"Initializing FaceIntelligence (Buffalo_L - ArcFace r100/r200)...")
        # Prepare InsightFace app
        self.app = FaceAnalysis(name=name, providers=providers)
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
