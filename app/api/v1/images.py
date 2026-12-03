"""Images API — delegates to ImageAlbumService."""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ...api.deps import get_image_album_service
from ...schemas.album import ImageMetadataCreate, ImageResponse, PresignedUploadResponse
from ...services.image_album_service import ImageAlbumService
from ...services.storage import storage_service

router = APIRouter()


@router.post("/{album_id}/presigned-upload", response_model=PresignedUploadResponse)
async def get_presigned_upload_url(
    album_id: int,
    filename: str,
    content_type: str = "image/jpeg",
    expires_in: int = 3600,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    upload_url, object_key, exp = await svc.presigned_upload(
        album_id, filename, content_type, expires_in
    )
    return PresignedUploadResponse(upload_url=upload_url, s3_key=object_key, expires_in=exp)


@router.post("/{album_id}/images", response_model=ImageResponse)
async def register_uploaded_image(
    album_id: int,
    payload: ImageMetadataCreate,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    return await svc.register_image(album_id, payload)


@router.get("/local/{image_id}")
async def local_image(
    image_id: int,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    image = await svc._images.get_by_id(image_id)
    if image is None or not image.storage_path:
        raise HTTPException(status_code=404, detail="Image not found")
    path = storage_service.local_path(image.storage_path)
    if path is None:
        raise HTTPException(status_code=404, detail="Image file not found")
    return FileResponse(path)


@router.get("/{album_id}/images", response_model=list[ImageResponse])
async def list_album_images(
    album_id: int,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    return await svc.list_images(album_id)


@router.get("/{album_id}/images/{image_id}", response_model=ImageResponse)
async def get_image(
    album_id: int,
    image_id: int,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    return await svc.get_image(album_id, image_id)


@router.post("/{album_id}/upload")
async def upload_images_legacy(
    album_id: int,
    files: list[UploadFile] = File(...),
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    n, aid = await svc.upload_legacy(album_id, files)
    return {"message": f"Uploaded {n} images", "album_id": aid}


@router.patch("/{album_id}/images/{image_id}", response_model=ImageResponse)
async def save_image_edit(
    album_id: int,
    image_id: int,
    payload: dict,
    svc: ImageAlbumService = Depends(get_image_album_service),
):
    """Keep photo-level edit parameters (tone, crop, strokes) with the photo.
    They are non-destructive: the stored file is never changed."""
    image = await svc.get_image(album_id, image_id)
    params = payload.get("edit_params")
    if not isinstance(params, dict):
        raise HTTPException(status_code=422, detail="edit_params must be an object")
    meta = dict(image.technical_metadata or {})
    meta["edit_params"] = params
    image.technical_metadata = meta
    await svc._images.commit()
    await svc._images.refresh(image)
    return image
