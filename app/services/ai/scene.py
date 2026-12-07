import torch
from PIL import Image
import open_clip
import os
import cv2

# The stored embedding column is 1280-dim (ViT-H/14). A smaller model can be chosen
# for low-memory hosts via SCENE_CLIP_MODEL / SCENE_CLIP_PRETRAINED; its vectors are
# zero-padded to SCENE_EMBED_DIM so they still fit the column (cosine similarity
# between vectors from the same model is unchanged by zero padding).
SCENE_EMBED_DIM = int(os.getenv("SCENE_EMBED_DIM", "1280"))


class SceneUnderstanding:
    def __init__(self, model_name=None, pretrained=None):
        model_name = model_name or os.getenv("SCENE_CLIP_MODEL", "ViT-H-14")
        pretrained = pretrained or os.getenv("SCENE_CLIP_PRETRAINED", "laion2b_s32b_b79k")
        # ViT-H/14 is the default large model chosen for accuracy (1280-dim embeddings)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            model_name, 
            pretrained=pretrained,
            device=self.device
        )
        self.tokenizer = open_clip.get_tokenizer(model_name)

    def generate_embedding(self, image_bgr):
        # Convert BGR to RGB
        image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(image_rgb)
        
        image_input = self.preprocess(pil_image).unsqueeze(0).to(self.device)
        
        with torch.no_grad(), torch.cuda.amp.autocast():
            image_features = self.model.encode_image(image_input)
            image_features /= image_features.norm(dim=-1, keepdim=True)

        vec = image_features.cpu().numpy().flatten().tolist()
        if len(vec) < SCENE_EMBED_DIM:
            vec = vec + [0.0] * (SCENE_EMBED_DIM - len(vec))
        return vec

scene_understanding = SceneUnderstanding()
