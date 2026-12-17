"""Album image upload registration and listing."""
import uuid

from fastapi import HTTPException, UploadFile

from ..models.models import Image
from ..repositories.album_repository import AlbumRepository
from ..repositories.image_repository import ImageRepository
from ..schemas.album import ImageMetadataCreate
from ..services.storage import storage_service
from ..worker import celery_app


def _queue(task: str, args: list) -> None:
    # Never wait on a missing broker: the photo is already analysed in _score_image.
    from ..core.broker import send_task_if_up

    send_task_if_up(task, args, queue="ai-analysis")


class ImageAlbumService:
    def __init__(self, albums: AlbumRepository, images: ImageRepository) -> None:
        self._albums = albums
        self._images = images

    async def presigned_upload(
        self, album_id: int, filename: str, content_type: str, expires_in: int
    ) -> tuple[str, str, int]:
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        ext = filename.split(".")[-1] if "." in filename else "jpg"
        unique_id = uuid.uuid4().hex
        object_key = storage_service.key_raw_upload(album_id, unique_id, ext)
        upload_url = storage_service.get_presigned_upload_url(object_key, content_type, expires_in)
        return upload_url, object_key, expires_in

    async def register_image(self, album_id: int, payload: ImageMetadataCreate) -> Image:
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        db_image = Image(
            album_id=album_id,
            storage_path=payload.s3_key,
            filename=payload.filename,
            width=payload.width,
            height=payload.height,
            exif=payload.exif,
            status="UPLOADED",
        )
        import asyncio

        # Analysis is CPU work: keep it off the event loop so other requests stay fast.
        await asyncio.to_thread(self._score_image, db_image)
        await self._images.add(db_image)
        await self._images.flush()
        await self._regroup(album_id)
        await self._images.commit()
        await self._images.refresh(db_image)
        _queue("preprocess_image", [db_image.id])
        self._attach_preview(db_image)
        return db_image

    def _score_image(self, img: Image) -> None:
        from .photo_assess import assess_bytes

        if not img.storage_path or not storage_service.exists(img.storage_path):
            return
        try:
            report = assess_bytes(storage_service.get_bytes(img.storage_path), filename=img.filename or "")
        except Exception:
            report = {"reject": True, "reasons": ["Could not read this file."], "quality": 0.0, "phash": None, "width": 0, "height": 0}
        img.technical_metadata = {k: v for k, v in report.items() if k != "face_boxes"}
        img.technical_metadata["face_boxes"] = report.get("face_boxes") or []
        img.quality_score = float(report.get("quality") or 0)
        img.width = report.get("width") or img.width
        img.height = report.get("height") or img.height
        img.cull_status = "rejected" if report.get("reject") else "active"
        img.status = "ANALYZED"

    async def _regroup(self, album_id: int) -> None:
        from .photo_assess import group_duplicates

        rows = await self._images.list_by_album(album_id)
        records = []
        for img in rows:
            meta = img.technical_metadata or {}
            if not meta.get("phash"):
                continue
            records.append(
                {
                    "id": img.id,
                    "phash": meta["phash"],
                    "quality": img.quality_score or 0,
                    "reject": img.cull_status == "rejected",
                    "reasons": list(meta.get("reasons") or []),
                }
            )
        group_duplicates(records)
        by_id = {rec["id"]: rec for rec in records}
        for img in rows:
            rec = by_id.get(img.id)
            if not rec or rec.get("reject"):
                continue
            meta = dict(img.technical_metadata or {})
            if rec.get("cull") == "culled":
                img.cull_status = "culled"
                meta["reasons"] = rec.get("reasons") or []
                meta["duplicate_of"] = rec.get("duplicate_of")
            else:
                img.cull_status = "active"
                meta["duplicate_of"] = None
            img.technical_metadata = meta

    def _attach_preview(self, img: Image) -> None:
        if img.storage_path and storage_service.local_path(img.storage_path):
            img.preview_url = f"/api/v1/images/local/{img.id}"
            return
        key = img.preview_url or img.storage_path
        if key:
            img.preview_url = storage_service.playback_url(key)

    async def list_images(self, album_id: int) -> list[Image]:
        rows = await self._images.list_by_album(album_id)
        for img in rows:
            self._attach_preview(img)
        return rows

    async def get_image(self, album_id: int, image_id: int) -> Image:
        img = await self._images.get_by_album_and_id(album_id, image_id)
        if not img:
            raise HTTPException(status_code=404, detail="Image not found")
        self._attach_preview(img)
        return img

    async def save_edit(self, album_id: int, image_id: int, edit_params: dict | None) -> Image:
        img = await self.get_image(album_id, image_id)
        if edit_params is not None:
            img.edit_params = edit_params
            await self._images.commit()
            await self._images.refresh(img)
        self._attach_preview(img)
        return img

    async def upload_legacy(self, album_id: int, files: list[UploadFile]) -> tuple[int, int]:
        if not await self._albums.get_by_id(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        uploaded: list[Image] = []
        for file in files:
            if not hasattr(file, "file") or not hasattr(file, "filename"):
                continue
            unique_id = uuid.uuid4().hex
            ext = (file.filename or "jpg").split(".")[-1]
            object_key = storage_service.key_raw_upload(album_id, unique_id, ext)
            storage_service.upload_file(
                file.file, object_key, content_type=getattr(file, "content_type", "image/jpeg")
            )
            db_image = Image(
                album_id=album_id,
                storage_path=object_key,
                filename=file.filename,
                status="UPLOADED",
            )
            import asyncio

            await asyncio.to_thread(self._score_image, db_image)
            await self._images.add(db_image)
            await self._images.flush()
            uploaded.append(db_image)
            _queue("preprocess_image", [db_image.id])
            self._attach_preview(db_image)
        await self._regroup(album_id)
        await self._images.commit()
        return len(uploaded), album_id
