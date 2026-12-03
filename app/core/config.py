from pathlib import Path

from pydantic_settings import BaseSettings
from typing import Literal

EnvType = Literal["development", "staging", "production"]

# Resolve .env next to backend folder (parent of app/)
_backend_dir = Path(__file__).resolve().parent.parent.parent
_env_file = _backend_dir / ".env"


class Settings(BaseSettings):
    PROJECT_NAME: str = "AI Album Automation SaaS"
    API_V1_STR: str = "/api/v1"

    # Environment: development | staging | production (affects strictness, logging, backups)
    ENV: EnvType = "development"

    # Storage (MinIO/S3)
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_SECURE: bool = False
    MINIO_BUCKET_NAME: str = "albums"
    
    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres_local:postgres123@localhost:5433/album_db"
    
    # Redis (Celery)
    REDIS_URL: str = "redis://localhost:6379/0"

    # Auth (JWT)
    SECRET_KEY: str = "change-me-in-production-use-env"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Color / print (optional)
    OUTPUT_ICC_PROFILE_PATH: str | None = None  # Path to printer ICC profile for sRGB -> output
    PDF_X_OUTPUT: bool = False  # Emit PDF/X-4 when True (output intent embedded)
    USE_32BIT_INTERNAL: bool = False  # Use 32-bit float for color pipeline when True (PIL mode F)

    # Matching: max times same image can be assigned to slots (1 = no reuse; 2+ allows with penalty)
    MAX_SLOT_USES_PER_IMAGE: int = 1
    DUPLICATE_USE_PENALTY: float = 0.5  # Score multiplier per prior use when MAX_SLOT_USES_PER_IMAGE > 1

    # ATU (Template extraction service) integration
    ATU_API_BASE_URL: str = "http://localhost:8012/api/v1"

    # local | s3 | auto (try MinIO, fall back to disk)
    STORAGE_BACKEND: str = "auto"
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8001"
    # Print locks for the studio. Catalog cards are not invented to match these.
    PRINT_DPI: int = 300
    PRINT_BIT_DEPTH: int = 16
    # Comma-separated real sheet sizes, or * once the 50-per-category library is live.
    # Until then only the 15×28 Drive pack is real; 12×30 / 12×36 are placeholders.
    CATALOG_REAL_SIZES: str = "15x28"

    class Config:
        case_sensitive = True
        extra = "ignore"  # ignore extra env vars (e.g. KMP_DUPLICATE_LIB_OK) in .env
        env_file = str(_env_file) if _env_file.exists() else None
        env_file_encoding = "utf-8"

settings = Settings()
