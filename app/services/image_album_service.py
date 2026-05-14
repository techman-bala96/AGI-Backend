"""Album image upload registration and listing."""
import uuid

from fastapi import HTTPException, UploadFile

from ..models.models import Image
from ..repositories.album_repository import AlbumRepository
from ..repositories.image_repository import ImageRepository
from ..schemas.album import ImageMetadataCreate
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
        await self._images.add(db_image)
        await self._images.commit()
        await self._images.refresh(db_image)
        celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
        return db_image

    async def list_images(self, album_id: int) -> list[Image]:
        return await self._images.list_by_album(album_id)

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
            await self._images.add(db_image)
            await self._images.flush()
            uploaded.append(db_image)
            celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
        await self._images.commit()
        return len(uploaded), album_id
