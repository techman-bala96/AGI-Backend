import numpy as np
import cv2
import os

# Optional SAM: lazy import and lazy predictor
_sam_predictor = None


def _get_sam_predictor():
    """Lazy-load SAM predictor from checkpoint. Returns None if segment_anything not installed or checkpoint missing."""
    global _sam_predictor
    if _sam_predictor is not None:
        return _sam_predictor
    checkpoint = os.environ.get("SAM_CHECKPOINT") or os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "sam_checkpoint", "sam_vit_b_01ec64.pth"
    )
    if not os.path.isfile(checkpoint):
        return None
    try:
        from segment_anything import sam_model_registry, SamPredictor
        import torch
        # Prefer ViT-B for speed; ViT-H for max quality
        model_type = "vit_b"
        if "vit_h" in checkpoint.lower():
            model_type = "vit_h"
        elif "vit_l" in checkpoint.lower():
            model_type = "vit_l"
        sam = sam_model_registry[model_type](checkpoint=checkpoint)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        sam.to(device)
        _sam_predictor = SamPredictor(sam)
        return _sam_predictor
    except Exception:
        return None


def _get_sam_mask(image_bgr, face_bboxes_xyxy):
    """
    Run SAM with box prompt (union of face bboxes). Returns binary mask (H,W) or None.
    face_bboxes_xyxy: list of [x1,y1,x2,y2] in image pixel coords.
    """
    predictor = _get_sam_predictor()
    if predictor is None or not face_bboxes_xyxy:
        return None
    try:
        image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        predictor.set_image(image_rgb, image_format="RGB")
        arr = np.array(face_bboxes_xyxy, dtype=np.float64)
        x1, y1 = np.min(arr[:, 0]), np.min(arr[:, 1])
        x2, y2 = np.max(arr[:, 2]), np.max(arr[:, 3])
        box = np.array([x1, y1, x2, y2])
        masks, iou_pred, _ = predictor.predict(box=box, multimask_output=True)
        # Pick best mask by IOU
        best_idx = int(np.argmax(iou_pred))
        return masks[best_idx].astype(np.uint8)
    except Exception:
        return None


class PrecisionCropEngine:
    """
    Intelligent cropping based on subject prominence, landmark centering,
    and optional SAM (Segment Anything) for exact subject segmentation.
    """
    def __init__(self, safety_margin=0.15):
        self.safety_margin = safety_margin

    def get_smart_crop(self, image_bgr, faces, target_aspect_ratio, use_sam=True):
        """
        Calculates the best crop rectangle. If use_sam is True and SAM is available,
        uses Segment Anything to segment subject(s) and fits crop to mask + margin; otherwise
        uses face bbox union + margin.
        """
        h, w = image_bgr.shape[:2]

        if not faces:
            return self._center_crop(w, h, target_aspect_ratio)

        # Face bboxes: support dict with 'bbox' or list [x1,y1,x2,y2]
        bbox_list = []
        for f in faces:
            bb = f.get("bbox", f) if isinstance(f, dict) else f
            if isinstance(bb, (list, tuple)) and len(bb) >= 4:
                bbox_list.append([float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])])
        if not bbox_list:
            return self._center_crop(w, h, target_aspect_ratio)

        # 1. SAM path: get mask and crop from mask bounding rect
        if use_sam:
            sam_mask = _get_sam_mask(image_bgr, bbox_list)
            if sam_mask is not None:
                return self._crop_from_mask(image_bgr.shape, sam_mask, target_aspect_ratio)

        # 2. Fallback: bounding box union of all faces
        bboxes = np.array(bbox_list)
        x1, y1 = np.min(bboxes[:, 0]), np.min(bboxes[:, 1])
        x2, y2 = np.max(bboxes[:, 2]), np.max(bboxes[:, 3])
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2
        box_w = x2 - x1
        box_h = y2 - y1
        expanded_w = box_w * (1 + self.safety_margin * 2)
        expanded_h = box_h * (1 + self.safety_margin * 2)
        current_aspect = expanded_w / expanded_h
        if current_aspect > target_aspect_ratio:
            crop_h = expanded_h
            crop_w = expanded_h * target_aspect_ratio
        else:
            crop_w = expanded_w
            crop_h = expanded_w / target_aspect_ratio
        left = max(0, int(center_x - crop_w / 2))
        top = max(0, int(center_y - crop_h / 2))
        right = min(w, int(left + crop_w))
        bottom = min(h, int(top + crop_h))
        if right == w:
            left = max(0, int(w - crop_w))
        if bottom == h:
            top = max(0, int(h - crop_h))
        return {
            "x": left,
            "y": top,
            "width": right - left,
            "height": bottom - top,
            "confidence": 0.95,
        }

    def _crop_from_mask(self, shape, mask, target_aspect_ratio):
        """Compute crop rect from binary mask: bounding rect of mask + margin, then aspect-fit."""
        h, w = shape[:2]
        ys, xs = np.where(mask > 0)
        if ys.size == 0 or xs.size == 0:
            return self._center_crop(w, h, target_aspect_ratio)
        y1, y2 = int(ys.min()), int(ys.max()) + 1
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        content_w = x2 - x1
        content_h = y2 - y1
        margin_w = content_w * self.safety_margin
        margin_h = content_h * self.safety_margin
        x1 = max(0, int(x1 - margin_w))
        y1 = max(0, int(y1 - margin_h))
        x2 = min(w, int(x2 + margin_w))
        y2 = min(h, int(y2 + margin_h))
        content_w = x2 - x1
        content_h = y2 - y1
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2
        if (content_w / content_h) > target_aspect_ratio:
            crop_w = content_w
            crop_h = content_w / target_aspect_ratio
        else:
            crop_h = content_h
            crop_w = content_h * target_aspect_ratio
        left = max(0, int(center_x - crop_w / 2))
        top = max(0, int(center_y - crop_h / 2))
        right = min(w, int(left + crop_w))
        bottom = min(h, int(top + crop_h))
        if right == w:
            left = max(0, int(w - crop_w))
        if bottom == h:
            top = max(0, int(h - crop_h))
        return {
            "x": left,
            "y": top,
            "width": right - left,
            "height": bottom - top,
            "confidence": 0.98,
        }

    def _center_crop(self, w, h, aspect):
        if w / h > aspect:
            new_w = h * aspect
            left = (w - new_w) / 2
            return {"x": int(left), "y": 0, "width": int(new_w), "height": h}
        else:
            new_h = w / aspect
            top = (h - new_h) / 2
            return {"x": 0, "y": int(top), "width": w, "height": int(new_h)}


crop_engine = PrecisionCropEngine()
