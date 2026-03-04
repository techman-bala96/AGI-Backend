from celery import Celery
import cv2
import numpy as np
import io
import asyncio
from sqlalchemy import select
from .core.config import settings
from .db.session import AsyncSessionLocal
from .models.models import Image, Face, DetectedObject, Album, RenderJob

import sys
_is_windows = sys.platform == "win32"

celery_app = Celery(
    "worker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)
# On Windows, prefork pool is not available; use solo so the worker stays running
if _is_windows:
    celery_app.conf.worker_pool = "solo"
celery_app.conf.task_routes = {
    "preprocess_image": {"queue": "ai-analysis"},
    "batch_process_album": {"queue": "ai-analysis"},
    "auto_fill_album": {"queue": "auto-fill"},
    "render_album_task": {"queue": "render"},
}
celery_app.conf.task_serializer = "json"
celery_app.conf.result_serializer = "json"
celery_app.conf.accept_content = ["json"]

async def _preprocess_image_async(image_id: int):
    # Lazy imports so worker starts without loading MinIO/face models
    from .services.storage import storage_service
    from .services.ai.face import face_intelligence
    from .services.ai.object import object_detection
    from .services.ai.scene import scene_understanding
    from .services.ai.emotion import emotion_scoring
    from .services.ai.metadata import extract_technical_metadata
    from .services.ai.pose import detect_pose

    async with AsyncSessionLocal() as db:
        # Fetch image record
        result = await db.execute(select(Image).where(Image.id == image_id))
        db_image = result.scalar_one_or_none()
        if not db_image:
            return f"Image {image_id} not found"

        # Download image from MinIO into buffer for OpenCV
        response = storage_service.s3.get_object(Bucket=storage_service.bucket_name, Key=db_image.storage_path)
        image_data = response['Body'].read()
        nparr = np.frombuffer(image_data, np.uint8)
        image_bgr = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        if image_bgr is None:
            return f"Failed to decode image {image_id}"

        # 1. Technical Metadata
        meta = extract_technical_metadata(image_bgr)
        pose_data = detect_pose(image_bgr)
        if pose_data:
            meta["pose"] = pose_data
        db_image.aspect_ratio = meta["aspect_ratio"]
        db_image.resolution = {"width": meta["width"], "height": meta["height"]}
        db_image.technical_metadata = meta

        # 2. Scene Embedding (CLIP)
        db_image.scene_embedding = scene_understanding.generate_embedding(image_bgr)

        # 3. Face Intelligence
        faces = face_intelligence.detect_and_embed(image_bgr)
        smiles = emotion_scoring.detect_smile(image_bgr)
        eye_opens = emotion_scoring.detect_eye_open(image_bgr)
        for i, face_data in enumerate(faces):
            smile_score = smiles[i] if i < len(smiles) else 0.0
            eye_open = eye_opens[i] if i < len(eye_opens) else None
            face = Face(
                image_id=image_id,
                bounding_box=face_data["bbox"],
                embedding=face_data["embedding"],
                smile_score=smile_score,
                eye_open_score=eye_open,
                confidence=float(face_data.get("score", 1.0)),
                landmarks=face_data.get("landmark"),
                pose=face_data.get("pose"),
            )
            db.add(face)

        # 4. Object Detection
        objects = object_detection.detect(image_bgr)
        for obj_data in objects:
            obj = DetectedObject(
                image_id=image_id,
                label=obj_data["label"],
                confidence=obj_data["confidence"],
                bounding_box=obj_data["bbox"]
            )
            db.add(obj)

        # 5. Quality score (sharpness, exposure, smile)
        avg_smile = np.mean(smiles) if smiles else 0.0
        db_image.quality_score = min(1.0, (meta.get("sharpness", 0) / 1000.0) * 0.5 + (avg_smile * 0.5))
        db_image.width = meta.get("width")
        db_image.height = meta.get("height")
        db_image.status = "ANALYZED"

        # 6. WebP preview (previews/album_id/image_id.webp)
        try:
            from PIL import Image as PILImage
            rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
            pil = PILImage.fromarray(rgb)
            w, h = pil.size
            max_side = 800
            if max(w, h) > max_side:
                resample = getattr(PILImage, "Resampling", None)
                pil.thumbnail((max_side, max_side), resample.LANCZOS if resample else PILImage.LANCZOS)
            buf = io.BytesIO()
            pil.save(buf, "WEBP", quality=85)
            preview_key = storage_service.key_preview(db_image.album_id, image_id)
            storage_service.upload_bytes(buf.getvalue(), preview_key, content_type="image/webp")
            db_image.preview_url = preview_key
        except Exception:
            pass

        await db.commit()
        return f"Processed image {image_id}: {len(faces)} faces, {len(objects)} objects"

@celery_app.task(name="preprocess_image")
def preprocess_image(image_id: int):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(_preprocess_image_async(image_id))
    finally:
        loop.close()

@celery_app.task(name="batch_process_album")
def batch_process_album(album_id: int):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(_batch_process_async(album_id))
    finally:
        loop.close()


async def _batch_process_async(album_id: int):
    from .services.culling import culling_service
    async with AsyncSessionLocal() as db:
        await culling_service.process_album_culling(album_id, db)
        return f"Batch processed album {album_id}: Auto-culling complete"


@celery_app.task(name="auto_fill_album", bind=True)
def auto_fill_album(self, album_id: int):
    """Page 7: Auto-fill slots using rules and hybrid scoring."""
    from .services.matching import slot_matching_service
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        result = loop.run_until_complete(_auto_fill_async(album_id))
        return result
    except Exception as e:
        loop.run_until_complete(_set_album_status(album_id, "FAILED"))
        raise
    finally:
        loop.close()


async def _auto_fill_async(album_id: int):
    async with AsyncSessionLocal() as db:
        await slot_matching_service.match_slots(album_id, db)
        result = await db.execute(select(Album).where(Album.id == album_id))
        album = result.scalar_one_or_none()
        if album:
            album.status = "AUTO_FILLED"
            await db.commit()
        return f"Auto-filled album {album_id}"


async def _set_album_status(album_id: int, status: str):
    async with AsyncSessionLocal() as db:
        r = await db.execute(select(Album).where(Album.id == album_id))
        a = r.scalar_one_or_none()
        if a:
            a.status = status
            await db.commit()


@celery_app.task(name="render_album_task", bind=True)
def render_album_task(self, album_id: int, job_id: int):
    """Page 9: Render album to 300 DPI TIFF/PDF, upload to S3, update RenderJob."""
    from .services.export import export_service
    job_id_out, err = export_service.render_album_to_s3_sync(album_id, job_id)
    if err:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_mark_render_failed(job_id, err))
        finally:
            loop.close()
        raise RuntimeError(err)
    return f"Render completed job {job_id}"


async def _mark_render_failed(job_id: int, error_message: str):
    from datetime import datetime
    async with AsyncSessionLocal() as db:
        r = await db.execute(select(RenderJob).where(RenderJob.id == job_id))
        job = r.scalar_one_or_none()
        if job:
            job.status = "FAILED"
            job.error_message = error_message
            job.finished_at = datetime.utcnow()
            album = (await db.execute(select(Album).where(Album.id == job.album_id))).scalar_one_or_none()
            if album:
                album.status = "FAILED"
            await db.commit()
