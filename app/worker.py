from celery import Celery
import cv2
import numpy as np
import io
import asyncio

from .core.config import settings
from .db.session import AsyncSessionLocal
from .models.models import Face, DetectedObject
from .repositories.album_repository import SqlAlchemyAlbumRepository
from .repositories.export_repository import SqlAlchemyRenderJobFailureRepository
from .repositories.image_repository import SqlAlchemyImageRepository
from .repositories.slot_matching_repository import SqlAlchemySlotMatchingRepository

import sys
_is_windows = sys.platform == "win32"

celery_app = Celery(
    "worker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)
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


def _run_coro(coro):
    """Run an async coroutine on a fresh event loop and dispose the async engine.

    Celery solo/prefork workers reuse the process; leaving AsyncEngine connections
    bound to a closed loop causes: Task got Future attached to a different loop.
    """
    from .db.session import engine as async_engine

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        try:
            loop.run_until_complete(async_engine.dispose())
        except Exception:
            pass
        loop.close()


async def _preprocess_image_async(image_id: int):
    from .services.storage import storage_service
    from .services.ai.face import face_intelligence
    from .services.ai.object import object_detection
    from .services.ai.scene import scene_understanding
    from .services.ai.emotion import emotion_scoring
    from .services.ai.metadata import extract_technical_metadata
    from .services.ai.pose import detect_pose

    async with AsyncSessionLocal() as db:
        images = SqlAlchemyImageRepository(db)
        db_image = await images.get_by_id(image_id)
        if not db_image:
            return f"Image {image_id} not found"

        image_data = storage_service.read_bytes(db_image.storage_path)
        nparr = np.frombuffer(image_data, np.uint8)
        image_bgr = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        if image_bgr is None:
            return f"Failed to decode image {image_id}"

        meta = extract_technical_metadata(image_bgr)
        pose_data = detect_pose(image_bgr)
        if pose_data:
            meta["pose"] = pose_data
        db_image.aspect_ratio = meta["aspect_ratio"]
        db_image.resolution = {"width": meta["width"], "height": meta["height"]}
        db_image.technical_metadata = meta

        db_image.scene_embedding = scene_understanding.generate_embedding(image_bgr)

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
            await images.add_face(face)

        objects = object_detection.detect(image_bgr)
        for obj_data in objects:
            obj = DetectedObject(
                image_id=image_id,
                label=obj_data["label"],
                confidence=obj_data["confidence"],
                bounding_box=obj_data["bbox"],
            )
            await images.add_object(obj)

        avg_smile = np.mean(smiles) if smiles else 0.0
        db_image.quality_score = min(1.0, (meta.get("sharpness", 0) / 1000.0) * 0.5 + (avg_smile * 0.5))
        db_image.width = meta.get("width")
        db_image.height = meta.get("height")
        db_image.status = "ANALYZED"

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

        await images.commit()
        return f"Processed image {image_id}: {len(faces)} faces, {len(objects)} objects"


@celery_app.task(name="preprocess_image")
def preprocess_image(image_id: int):
    return _run_coro(_preprocess_image_async(image_id))


@celery_app.task(name="batch_process_album")
def batch_process_album(album_id: int):
    return _run_coro(_batch_process_async(album_id))


async def _batch_process_async(album_id: int):
    from .services.culling import culling_service
    async with AsyncSessionLocal() as db:
        await culling_service.process_album_culling(album_id, SqlAlchemyImageRepository(db))
        return f"Batch processed album {album_id}: Auto-culling complete"


@celery_app.task(name="auto_fill_album", bind=True)
def auto_fill_album(self, album_id: int):
    try:
        return _run_coro(_auto_fill_async(album_id))
    except Exception:
        _run_coro(_set_album_status(album_id, "FAILED"))
        raise


async def _auto_fill_async(album_id: int):
    from .services.matching import slot_matching_service
    async with AsyncSessionLocal() as db:
        from .services.real_fill_job import fill_real_psd
        match_repo = SqlAlchemySlotMatchingRepository(db)
        if await fill_real_psd(db, album_id):
            pass  # real PSD sheets: face and body safe cover crops
        elif not await _fill_from_library(db, album_id):
            await slot_matching_service.match_slots(album_id, match_repo)
        albums = SqlAlchemyAlbumRepository(db)
        album = await albums.get_by_id(album_id)
        if album:
            if album.template_set_id:
                problems = await _admin_fill_problems(db, album_id)
                config = dict(album.background_config or {})
                config["quality_gate"] = {"passed": not problems, "problems": problems}
                album.background_config = config
                album.status = "AUTO_FILLED" if not problems else "FAILED"
            else:
                album.status = "AUTO_FILLED"
            await albums.commit()
        return f"Auto-filled album {album_id}"


def _face_xywh(box):
    b = _as_box(box)
    return [b["x"], b["y"], b["w"], b["h"]] if b else None


async def _fill_from_library(db, album_id: int) -> bool:
    """Albums built from the spread library are filled by the library engine, using the uploaded photos
    as its pool. Returns False when the album does not use a library plan."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from .models.models import Album, Image, Sheet, Slot, Template
    from .services.album_plan import run_engine_fill

    album = (await db.execute(select(Album).where(Album.id == album_id))).scalar_one_or_none()
    if album is None or not album.template_id:
        return False
    template = (await db.execute(select(Template).where(Template.id == album.template_id))).scalar_one_or_none()
    library = (template.template_json or {}).get("library") if template else None
    if not library:
        return False
    sheets = (await db.execute(
        select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order)
        .options(selectinload(Sheet.slots))
    )).scalars().all()
    order = [int((sh.layout_json or {}).get("engine_index") or 0) for sh in sheets]
    if not sheets or not all(order):
        return False
    images = (await db.execute(
        select(Image).where(Image.album_id == album_id).options(selectinload(Image.faces))
    )).scalars().all()
    files = []
    for img in images:
        if not img.filename or (img.cull_status or "") == "culled":
            continue
        meta = img.technical_metadata or {}
        files.append({
            "id": img.id, "filename": img.filename,
            "width": img.width or meta.get("width") or 1, "height": img.height or meta.get("height") or 1,
            "faces": [b for b in (_face_xywh(f.bounding_box) for f in (img.faces or [])) if b],
        })
    result = await asyncio.to_thread(run_engine_fill, library, order, files)
    pages = {p["index"]: p for p in result["pages"]}
    width, height = float(result["width"]), float(result["height"])
    for sheet in sheets:
        page = pages.get(int((sheet.layout_json or {}).get("engine_index") or 0))
        slots = sorted(sheet.slots, key=lambda sl: sl.id)
        if page is not None and page["slots"] and not slots:
            # The spread has windows in the library plan but none in the stored layout: show them as
            # empty windows for manual review rather than a blank page.
            for k, placed in enumerate(page["slots"]):
                x, y, w, h = placed["rect"]
                brief = {"scene_type": placed.get("shot_type"), "chapter": placed.get("chapter"),
                         "must_include_roles": placed.get("roles") or [], "requirement": placed.get("requirement"),
                         "shot_type": placed.get("shot_type")}
                slot = Slot(sheet_id=sheet.id, slot_id_in_layout=placed["slot_name"], x_pct=100 * x / width,
                            y_pct=100 * y / height, width_pct=100 * w / width, height_pct=100 * h / height,
                            z_index=k, instructions={"brief": brief, "slot_brief": brief, "scene_type": brief["scene_type"],
                                                     "chapter": brief["chapter"], "text": "Manual review: " + str(page["review"] or "")},
                            status="FLAGGED")
                db.add(slot)
            continue
        if page is None or len(page["slots"]) != len(slots):
            continue
        for slot, placed in zip(slots, page["slots"]):
            if page["review"] is None and placed.get("upload_id"):
                x, y, w, h = placed["crop"]
                iw, ih = float(placed["width"]), float(placed["height"])
                slot.image_id = placed["upload_id"]
                slot.score = 1.0
                slot.status = "AUTO_FILLED"
                slot.crop_data = {
                    "crop_region": [x / iw, y / ih, w / iw, h / ih],
                    "scale": 1.0, "offset_x": 0.0, "offset_y": 0.0, "rotation": 0.0,
                }
            else:
                slot.image_id = None
                slot.status = "FLAGGED"
                slot.crop_data = None
    await db.flush()
    return True


async def _admin_fill_problems(db, album_id: int) -> list[str]:
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from .models.models import Album, Image, Sheet, Slot
    from .services.admin_quality_gate import filled_problems

    result = await db.execute(
        select(Album)
        .where(Album.id == album_id)
        .options(
            selectinload(Album.sheets)
            .selectinload(Sheet.slots)
            .selectinload(Slot.image)
            .selectinload(Image.faces),
            selectinload(Album.sheets)
            .selectinload(Sheet.slots)
            .selectinload(Slot.image)
            .selectinload(Image.objects),
        )
    )
    album = result.scalar_one_or_none()
    if album is None:
        return ["album not found"]
    assignments = []
    for sheet in album.sheets or []:
        for slot in sheet.slots or []:
            instructions = slot.instructions or {}
            brief = instructions.get("slot_brief") or {}
            image = slot.image
            faces = []
            labels = []
            object_box = None
            if image is not None:
                for face in image.faces or []:
                    box = _as_box(face.bounding_box)
                    if box:
                        faces.append(box)
                for obj in image.objects or []:
                    if obj.label:
                        labels.append(str(obj.label))
                    if object_box is None:
                        object_box = _as_box(obj.bounding_box)
            required = list(brief.get("required_objects") or instructions.get("required_objects") or [])
            shot = brief.get("shot_type") or instructions.get("shot_type")
            assignments.append(
                {
                    "slot_id": slot.slot_id_in_layout,
                    "image_id": slot.image_id,
                    "requirement": brief.get("requirement") or instructions.get("requirement"),
                    "required_objects": required,
                    "detected_labels": labels,
                    "face_boxes": faces,
                    "crop": _as_box(slot.crop_data),
                    "whole_object": shot == "detail",
                    "object_box": object_box,
                }
            )
    return filled_problems(assignments)


def _as_box(value) -> dict | None:
    if isinstance(value, dict) and {"x", "y", "w", "h"} <= set(value):
        return {"x": value["x"], "y": value["y"], "w": value["w"], "h": value["h"]}
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        return {"x": value[0], "y": value[1], "w": value[2], "h": value[3]}
    return None


async def _set_album_status(album_id: int, status: str):
    async with AsyncSessionLocal() as db:
        ar = SqlAlchemyAlbumRepository(db)
        a = await ar.get_by_id(album_id)
        if a:
            a.status = status
            await ar.commit()


@celery_app.task(name="render_album_task", bind=True)
def render_album_task(self, album_id: int, job_id: int):
    from .services.export import export_service
    _job_id_out, err = export_service.render_album_to_s3_sync(album_id, job_id)
    if err:
        _run_coro(_mark_render_failed(job_id, err))
        raise RuntimeError(err)
    return f"Render completed job {job_id}"


async def _mark_render_failed(job_id: int, error_message: str):
    from datetime import datetime
    async with AsyncSessionLocal() as db:
        fr = SqlAlchemyRenderJobFailureRepository(db)
        job = await fr.get_job(job_id)
        if job:
            job.status = "FAILED"
            job.error_message = error_message
            job.finished_at = datetime.utcnow()
            album = await fr.get_album(job.album_id)
            if album:
                album.status = "FAILED"
            await fr.commit()
