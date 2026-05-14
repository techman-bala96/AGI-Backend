"""Auth API: login, register, me — delegates to AuthService."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ...api.deps import CurrentUser, get_auth_service
from ...schemas.album import UserCreate, UserResponse
from ...core.pii_encryption import decrypt_pii
from ...services.auth_service import AuthService

router = APIRouter()


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: str
    password: str


@router.post("/login", response_model=Token)
async def login(payload: LoginRequest, auth: AuthService = Depends(get_auth_service)):
    token = await auth.login(payload.email, payload.password)
    return Token(access_token=token)


@router.post("/register", response_model=UserResponse)
async def register(
    payload: UserCreate,
    auth: AuthService = Depends(get_auth_service),
):
    return await auth.register(payload)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser):
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=decrypt_pii(user.full_name),
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )
