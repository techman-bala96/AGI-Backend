from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "ATU Template Service"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite+aiosqlite:///./atu_templates.db"
    storage_root: Path = Path("./storage")
    templates_root: str = "templates"
    public_base_url: str = "http://localhost:8000"
    # Internal-only deployments (secure test host): no API docs, no open CORS.
    hide_api_docs: bool = False
    cors_open: bool = True

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
