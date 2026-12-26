from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import Base, engine
from app.routes_templates import router as templates_router
from app.storage import ensure_dir

_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.hide_api_docs else {}
app = FastAPI(title=settings.app_name, **_docs)

if settings.cors_open:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

ensure_dir(settings.storage_root)
app.mount("/storage", StaticFiles(directory=settings.storage_root), name="storage")
app.include_router(templates_router, prefix=settings.api_prefix)


@app.on_event("startup")
async def startup() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}
