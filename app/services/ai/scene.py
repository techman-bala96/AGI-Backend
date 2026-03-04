import torch
from PIL import Image
import open_clip
import cv2

class SceneUnderstanding:
    def __init__(self, model_name='ViT-H-14', pretrained='laion2b_s32b_b79k'):
        # ViT-H/14 is the large model chosen for accuracy (1280-dim embeddings)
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
            
        return image_features.cpu().numpy().flatten().tolist()

scene_understanding = SceneUnderstanding()
