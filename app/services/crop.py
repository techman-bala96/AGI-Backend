import numpy as np

class SmartCropService:
    @staticmethod
    def calculate_crop(image_meta: dict, face_bboxes: list, slot_aspect_ratio: float):
        """
        Calculates the crop region (x, y, w, h) in normalized coordinates.
        """
        img_w = image_meta["width"]
        img_h = image_meta["height"]
        
        if not face_bboxes:
            # Center crop if no faces
            if (img_w / img_h) > slot_aspect_ratio:
                # Image is wider than slot
                new_w = img_h * slot_aspect_ratio
                return [(img_w - new_w) / 2 / img_w, 0, new_w / img_w, 1.0]
            else:
                # Image is taller than slot
                new_h = img_w / slot_aspect_ratio
                return [0, (img_h - new_h) / 2 / img_h, 1.0, new_h / img_h]

        # 1. Bounding box union
        bboxes = np.array(face_bboxes)
        min_x = np.min(bboxes[:, 0])
        min_y = np.min(bboxes[:, 1])
        max_x = np.max(bboxes[:, 2])
        max_y = np.max(bboxes[:, 3])
        
        content_w = max_x - min_x
        content_h = max_y - min_y
        content_center_x = (min_x + max_x) / 2
        content_center_y = (min_y + max_y) / 2
        
        # 2. Aspect ratio solver
        # We want a crop that contains the content and matches slot_aspect_ratio
        if (content_w / content_h) > slot_aspect_ratio:
            # Content is wider than slot
            crop_w = content_w * 1.2  # Add 20% margin
            crop_h = crop_w / slot_aspect_ratio
        else:
            # Content is taller than slot
            crop_h = content_h * 1.2
            crop_w = crop_h * slot_aspect_ratio
            
        # 3. Final bounds check and centering
        crop_x = content_center_x - (crop_w / 2)
        crop_y = content_center_y - (crop_h / 2)
        
        # Adjust if out of bounds
        if crop_x < 0: crop_x = 0
        if crop_y < 0: crop_y = 0
        if crop_x + crop_w > img_w: crop_w = img_w - crop_x
        if crop_y + crop_h > img_h: crop_h = img_h - crop_y
        
        return [
            float(crop_x / img_w), 
            float(crop_y / img_h), 
            float(crop_w / img_w), 
            float(crop_h / img_h)
        ]

smart_crop_service = SmartCropService()
