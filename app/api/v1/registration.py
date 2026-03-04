from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from ...db.session import get_db
from ...services.registration import person_registration_service
from pydantic import BaseModel
from typing import List

router = APIRouter()

class RegistrationRequest(BaseModel):
    role_name: str
    face_ids: List[int]

@router.post("/{album_id}/register")
async def register_persons(
    album_id: int,
    request: RegistrationRequest,
    db: AsyncSession = Depends(get_db)
):
    try:
        avg_embedding = await person_registration_service.register_role(
            album_id, 
            request.role_name, 
            request.face_ids, 
            db
        )
        if avg_embedding is None:
            raise HTTPException(status_code=400, detail="No faces found for registration")
            
        return {"message": f"Registered role {request.role_name}", "album_id": album_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
