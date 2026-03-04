"""Auth API: login, register, me. JWT Bearer for RBAC."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from ...db.session import get_db
from ...models.models import User
from ...schemas.album import UserCreate, UserResponse
from ...core.security import verify_password, get_password_hash, create_access_token
from ...core.pii_encryption import encrypt_pii, decrypt_pii
from ...api.deps import get_current_user, CurrentUser

router = APIRouter()


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: str
    password: str


@router.post("/login", response_model=Token)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.email == payload.email, User.is_active == True))
    user = result.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    token = create_access_token(subject=user.id, extra_claims={"role": user.role})
    return Token(access_token=token)


@router.post("/register", response_model=UserResponse)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.email == payload.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
        full_name=encrypt_pii(payload.full_name) if payload.full_name else None,
        role=payload.role or "DESIGNER",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return UserResponse(
        id=user.id, email=user.email, full_name=decrypt_pii(user.full_name), role=user.role,
        is_active=user.is_active, created_at=user.created_at,
    )


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser):
    return UserResponse(
        id=user.id, email=user.email, full_name=decrypt_pii(user.full_name), role=user.role,
        is_active=user.is_active, created_at=user.created_at,
    )
