"""Authentication use-cases (DIP: UserRepository)."""
from fastapi import HTTPException, status

from ..core.pii_encryption import decrypt_pii, encrypt_pii
from ..core.security import create_access_token, get_password_hash, verify_password
from ..models.models import User
from ..repositories.user_repository import UserRepository
from ..schemas.album import UserCreate, UserResponse


class AuthService:
    def __init__(self, users: UserRepository) -> None:
        self._users = users

    async def login(self, email: str, password: str) -> str:
        user = await self._users.get_active_by_email(email)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password",
            )
        if not verify_password(password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password",
            )
        return create_access_token(subject=user.id, extra_claims={"role": user.role})

    async def register(self, payload: UserCreate) -> UserResponse:
        if await self._users.email_exists(payload.email):
            raise HTTPException(status_code=400, detail="Email already registered")
        if (payload.role or "").strip().upper() == "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin accounts are not created through registration",
            )
        user = User(
            email=payload.email,
            hashed_password=get_password_hash(payload.password),
            full_name=encrypt_pii(payload.full_name) if payload.full_name else None,
            role=payload.role or "DESIGNER",
        )
        await self._users.add(user)
        await self._users.commit()
        await self._users.refresh(user)
        return UserResponse(
            id=user.id,
            email=user.email,
            full_name=decrypt_pii(user.full_name),
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
        )
