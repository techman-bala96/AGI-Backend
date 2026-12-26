from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings
from typing import Literal

EnvType = Literal["development", "staging", "production"]


def normalize_database_url(value):
    """Map postgres:// / postgresql:// / postgresql+psycopg2:// to postgresql+asyncpg://.

    Also renames libpq's ``sslmode`` query option to asyncpg's ``ssl``.
    """
    if not isinstance(value, str):
        return value
    url = value.strip()
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://", "postgresql+psycopg://"):
        if url.startswith(prefix):
            url = "postgresql+asyncpg://" + url[len(prefix):]
            break
    if url.startswith("postgresql+asyncpg://") and "sslmode=" in url:
        url = url.replace("sslmode=", "ssl=")
    return url

# Resolve .env next to backend folder (parent of app/)
_backend_dir = Path(__file__).resolve().parent.parent.parent
_env_file = _backend_dir / ".env"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Album Intelligence"
    API_V1_STR: str = "/api/v1"

    # Environment: development | staging | production (affects strictness, logging, backups)
    ENV: EnvType = "development"

    # Storage (MinIO/S3)
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_SECURE: bool = False
    MINIO_BUCKET_NAME: str = "albums"
    
    # Database. Hosted Postgres providers hand out postgresql:// or postgres:// URLs;
    # they are normalized to the async driver the app uses (see _normalize_database_url).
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
    # Seconds to wait for the template service (its first catalog build can be slow on small hosts).
    ATU_HTTP_TIMEOUT: int = 20

    # local | s3 | auto (try MinIO, fall back to disk)
    STORAGE_BACKEND: str = "auto"
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8001"
    # Print locks for the studio. Catalog cards are not invented to match these.
    PRINT_DPI: int = 300
    PRINT_BIT_DEPTH: int = 16
    # Comma-separated real sheet sizes, or * once the 50-per-category library is live.
    # Until then only the 15×28 Drive pack is real; 12×30 / 12×36 are placeholders.
    CATALOG_REAL_SIZES: str = "15x28"

    # ----- Secure test hosting (all off by default for local development) -----
    # When true: only ALLOWED_EMAILS + ADMIN_EMAILS can sign in or use the API,
    # self sign-up is closed, sessions are short and tied to one device.
    ACCESS_ALLOWLIST_ENFORCED: bool = False
    ALLOWED_EMAILS: str = ""          # comma separated tester emails
    ADMIN_EMAILS: str = ""            # comma separated owner/admin emails (Activity page, template admin)
    # Private tester list: when non-empty, only these emails can sign up or sign in.
    # Empty (default) keeps local development and existing behaviour unchanged.
    ALLOWED_TESTER_EMAILS: str = ""
    HIDE_API_DOCS: bool = False       # turn off /docs, /redoc, /openapi.json
    SESSION_MAX_MINUTES: int = 8 * 60  # hard expiry of a sign-in
    SESSION_IDLE_MINUTES: int = 60     # signed out after this long without activity
    SESSION_BIND_DEVICE: bool = True   # session only valid with the device fingerprint it started on
    RATE_LIMIT_LOGIN_PER_MIN: int = 8
    RATE_LIMIT_API_PER_MIN: int = 600
    BLOCK_AUTOMATED_CLIENTS: bool = False  # 403 for crawler / AI fetcher / script user agents
    EDGE_SHARED_SECRET: str = ""      # frontend edge -> backend activity ingest
    GEOIP_CITY_DB: str = ""           # optional offline .mmdb (e.g. DB-IP City Lite)
    TOR_EXIT_LIST: str = ""           # optional offline list of Tor exit IPs, one per line
    TRUST_PROXY_HEADERS: bool = False  # read client IP from CF-Connecting-IP / X-Forwarded-For
    WATERMARK_EXPORTS: bool = False   # burn the signed-in email + date into exported files
    # Alert delivery. No mail server is configured by default: alerts are stored and
    # shown on the Activity page. Set one of these to also deliver them.
    ALERT_WEBHOOK_URL: str = ""
    ALERT_SMTP_HOST: str = ""
    ALERT_SMTP_PORT: int = 587
    ALERT_SMTP_USER: str = ""
    ALERT_SMTP_PASSWORD: str = ""
    ALERT_SMTP_FROM: str = ""
    ALERT_EMAIL_TO: str = ""
    SQL_ECHO: bool = True

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_database_url(cls, value):
        return normalize_database_url(value)

    class Config:
        case_sensitive = True
        extra = "ignore"  # ignore extra env vars (e.g. KMP_DUPLICATE_LIB_OK) in .env
        env_file = str(_env_file) if _env_file.exists() else None
        env_file_encoding = "utf-8"

settings = Settings()
