"""Album image upload registration and listing."""
import uuid

from fastapi import HTTPException, UploadFile

from ..models.models import Image
from ..repositories.album_repository import AlbumRepository
from ..repositories.image_repository import ImageRepository
from ..schemas.album import ImageMetadataCreate
from ..services.photo_gate import assess_photo
from ..services.storage import storage_service
from ..worker import celery_app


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
        await self._apply_gate(album_id, db_image, payload.s3_key)
        await self._images.add(db_image)
        await self._images.commit()
        await self._images.refresh(db_image)
        try:
            celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
        except Exception:
            pass
        return db_image

    async def _apply_gate(self, album_id: int, image: Image, object_key: str) -> None:
        path = storage_service.local_path(object_key)
        if path is None:
            return
        data = path.read_bytes()
        seen = getattr(self, "_seen_hashes", None)
        if seen is None:
            rows = await self._images.list_by_album(album_id)
            seen = {
                str((row.technical_metadata or {}).get("sha256"))
                for row in rows
                if (row.technical_metadata or {}).get("sha256")
            }
            self._seen_hashes = seen
        report = assess_photo(data, seen)
        seen.add(report["sha256"])
        image.width = image.width or report["width"]
        image.height = image.height or report["height"]
        image.quality_score = report["quality_score"]
        image.cull_status = report["cull_status"]
        image.technical_metadata = {"sha256": report["sha256"], "reasons": report["reasons"]}

    async def list_images(self, album_id: int) -> list[Image]:
        rows = await self._images.list_by_album(album_id)
        for image in rows:
            if not image.preview_url and image.storage_path and storage_service.local_path(image.storage_path):
                image.preview_url = f"/api/v1/images/local/{image.id}"
        return rows

    async def get_image(self, album_id: int, image_id: int) -> Image:
        img = await self._images.get_by_album_and_id(album_id, image_id)
        if not img:
            raise HTTPException(status_code=404, detail="Image not found")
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
            await self._apply_gate(album_id, db_image, object_key)
            await self._images.add(db_image)
            await self._images.flush()
            uploaded.append(db_image)
            try:
                celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
            except Exception:
                db_image.status = "UPLOADED"
        await self._images.commit()
        return len(uploaded), album_id
