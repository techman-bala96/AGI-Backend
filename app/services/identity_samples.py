"""
Register identity from sample photos (before album uploads).
Downloads sample images from S3, runs face detection, computes centroid.
"""
import numpy as np
from ..services.storage import storage_service
from ..services.ai.face import face_intelligence
from ..core.pii_encryption import encrypt_pii


async def finalize_identity_from_sample_keys(
    identity_id: int,
    album_id: int,
    sample_keys: list[str],
) -> tuple[list[float] | None, str | None]:
    """
    Download each sample image from S3, detect faces, compute average embedding (centroid).
    Returns (centroid_list, None) on success or (None, error_message).
    """
    import cv2
    embeddings_list = []
    for key in sample_keys:
        try:
            local = storage_service.local_path(key)
            if local is not None:
                data = local.read_bytes()
            else:
                resp = storage_service.s3.get_object(Bucket=storage_service.bucket_name, Key=key)
                data = resp["Body"].read()
            nparr = np.frombuffer(data, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img is None:
                continue
            faces = face_intelligence.detect_and_embed(img)
            for f in faces:
                if "embedding" in f:
                    embeddings_list.append(np.asarray(f["embedding"]))
        except Exception:
            continue
    if not embeddings_list:
        return None, "No faces found in any sample image"
    avg = np.mean(embeddings_list, axis=0)
    avg /= np.linalg.norm(avg)
    return avg.tolist(), None
