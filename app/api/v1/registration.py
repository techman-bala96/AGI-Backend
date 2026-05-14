"""Face / identity registration for album roles — delegates to PersonRegistrationService."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ...api.deps import get_identity_repository, get_image_repository
from ...repositories.identity_repository import SqlAlchemyIdentityRegistrationRepository
from ...repositories.image_repository import SqlAlchemyImageRepository
from ...services.person_registration_service import person_registration_service

router = APIRouter()


class RegistrationRequest(BaseModel):
    role_name: str
    face_ids: list[int]


@router.post("/{album_id}/register")
async def register_persons(
    album_id: int,
    request: RegistrationRequest,
    images: SqlAlchemyImageRepository = Depends(get_image_repository),
    identities: SqlAlchemyIdentityRegistrationRepository = Depends(get_identity_repository),
):
    try:
        avg_embedding = await person_registration_service.register_role(
            album_id,
            request.role_name,
            request.face_ids,
            images,
            identities,
        )
        if avg_embedding is None:
            raise HTTPException(status_code=400, detail="No faces found for registration")
        return {"message": f"Registered role {request.role_name}", "album_id": album_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
