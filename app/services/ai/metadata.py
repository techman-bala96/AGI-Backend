import cv2
import numpy as np

def extract_technical_metadata(image_bgr):
    height, width = image_bgr.shape[:2]
    
    # Sharpness calculation using Laplacian variance
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    sharpness = cv2.Laplacian(gray, cv2.CV_64F).var()
    
    # Exposure calculation
    exposure = np.mean(gray)
    
    return {
        "width": width,
        "height": height,
        "aspect_ratio": width / height,
        "sharpness": float(sharpness),
        "exposure": float(exposure),
        "orientation": "landscape" if width >= height else "portrait"
    }
