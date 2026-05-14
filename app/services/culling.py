import numpy as np
from sklearn.cluster import AgglomerativeClustering

from ..repositories.image_repository import ImageRepository


class CullingService:
    @staticmethod
    async def process_album_culling(album_id: int, images_repo: ImageRepository):
        images = await images_repo.list_analyzed_by_album_with_scene_embedding(album_id)
        if not images:
            return
        embeddings = np.array([np.asarray(img.scene_embedding) for img in images])
        
        # 1. Clustering based on CLIP embeddings
        # Threshold for near-duplicates (CLIP similarity > 0.985)
        # Cosine distance = 1 - cosine similarity. 1 - 0.985 = 0.015
        clustering = AgglomerativeClustering(
            n_clusters=None,
            distance_threshold=0.015,
            metric='cosine',
            linkage='average'
        ).fit(embeddings)
        
        labels = clustering.labels_
        
        # 2. For each cluster, pick the best representative
        clusters = {}
        for idx, label in enumerate(labels):
            if label not in clusters:
                clusters[label] = []
            clusters[label].append(images[idx])
            
        for cluster_id, cluster_images in clusters.items():
            cluster_images.sort(key=lambda x: (x.quality_score or 0), reverse=True)
            for i, img in enumerate(cluster_images):
                img.cluster_id = int(cluster_id)
                img.cull_status = "active" if i == 0 else "culled"
                    
        await images_repo.commit()

culling_service = CullingService()
