"""
Images API: Page 5 – Presigned upload (direct to S3) + POST metadata, list images.
"""
from fastapi import APIRouter, Depends, HTTPException, File, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...db.session import get_db
from ...models.models import Image, Album
from ...schemas.album import ImageMetadataCreate, ImageResponse, PresignedUploadResponse
from ...services.storage import storage_service
from ...worker import celery_app
import uuid

router = APIRouter()


@router.post("/{album_id}/presigned-upload", response_model=PresignedUploadResponse)
async def get_presigned_upload_url(
    album_id: int,
    filename: str,
    content_type: str = "image/jpeg",
    expires_in: int = 3600,
    db: AsyncSession = Depends(get_db),
):
    """Get a presigned URL for client to upload image directly to S3 (Page 5)."""
    result = await db.execute(select(Album).where(Album.id == album_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Album not found")
    ext = filename.split(".")[-1] if "." in filename else "jpg"
    unique_id = uuid.uuid4().hex
    object_key = storage_service.key_raw_upload(album_id, unique_id, ext)
    upload_url = storage_service.get_presigned_upload_url(object_key, content_type, expires_in)
    return PresignedUploadResponse(upload_url=upload_url, s3_key=object_key, expires_in=expires_in)


@router.post("/{album_id}/images", response_model=ImageResponse)
async def register_uploaded_image(
    album_id: int,
    payload: ImageMetadataCreate,
    db: AsyncSession = Depends(get_db),
):
    """After client uploads to S3 via presigned URL, register image and trigger AI analysis (Page 5)."""
    result = await db.execute(select(Album).where(Album.id == album_id))
    if not result.scalar_one_or_none():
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
    db.add(db_image)
    await db.commit()
    await db.refresh(db_image)
    celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
    return db_image


@router.get("/{album_id}/images", response_model=list[ImageResponse])
async def list_album_images(album_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Image).where(Image.album_id == album_id))
    return result.scalars().all()


@router.get("/{album_id}/images/{image_id}", response_model=ImageResponse)
async def get_image(album_id: int, image_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Image).where(Image.id == image_id, Image.album_id == album_id)
    )
    img = result.scalar_one_or_none()
    if not img:
        raise HTTPException(status_code=404, detail="Image not found")
    return img


# ----- Legacy: multipart upload through API -----
@router.post("/{album_id}/upload")
async def upload_images_legacy(
    album_id: int,
    files: list[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Legacy: upload files through API. Prefer presigned URL + POST /images for large files."""
    uploaded = []
    for file in files:
        if not hasattr(file, "file") or not hasattr(file, "filename"):
            continue
        unique_id = uuid.uuid4().hex
        ext = (file.filename or "jpg").split(".")[-1]
        object_key = storage_service.key_raw_upload(album_id, unique_id, ext)
        storage_service.upload_file(file.file, object_key, content_type=getattr(file, "content_type", "image/jpeg"))
        db_image = Image(
            album_id=album_id,
            storage_path=object_key,
            filename=file.filename,
            status="UPLOADED",
        )
        db.add(db_image)
        await db.flush()
        uploaded.append(db_image)
        celery_app.send_task("preprocess_image", args=[db_image.id], queue="ai-analysis")
    await db.commit()
    return {"message": f"Uploaded {len(uploaded)} images", "album_id": album_id}
