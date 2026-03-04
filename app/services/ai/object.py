from ultralytics import YOLO
import cv2

class ObjectDetection:
    def __init__(self, model_path='yolov8x.pt'):
        # Using YOLOv8x (largest model) for max accuracy and better recall
        self.model = YOLO(model_path)

    def detect(self, image_bgr):
        results = self.model(image_bgr, verbose=False)
        detections = []
        for result in results:
            for box in result.boxes:
                detections.append({
                    "bbox": box.xyxy[0].tolist(),
                    "confidence": float(box.conf[0]),
                    "label": self.model.names[int(box.cls[0])]
                })
        return detections

object_detection = ObjectDetection()
