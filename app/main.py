# Allow duplicate OpenMP runtimes (e.g. PyTorch + NumPy/MKL) to avoid OMP Error #15 on Windows
import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from .api.v1 import (
    activity,
    admin_template_sets,
    albums,
    auth,
    event_types,
    images,
    registration,
    role_packs,
    slot_assignments,
    edits,
    film_bridge,
    render,
    slot_rules,
    studio,
    studio_uploads,
    template_sets,
    templates,
    video_studio,
)
from .core.config import settings
from .core.guard import guard
from .db.session import Base, engine, AsyncSessionLocal
from .models import models  # noqa: F401 - ensure all tables are on Base.metadata
from .models.models import EventType
from .repositories.event_type_repository import SqlAlchemyEventTypeRepository
from .repositories.role_pack_repository import SqlAlchemyRolePackRepository
from .services.role_pack_seed import EVENT_TYPE_SEEDS
from .services.role_pack_service import RolePackService

logger = logging.getLogger("uvicorn.error")

DEFAULT_EVENT_TYPES = [
    (name, slug, desc, pack) for name, slug, desc, pack in EVENT_TYPE_SEEDS
]


def _run_alembic_upgrade():
    """Run alembic upgrade head (creates tables using migration, works without pgvector)."""
    import os
    from alembic import command
    from alembic.config import Config
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(backend_dir, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(backend_dir, "alembic"))
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Auto-create all tables on startup if they don't exist
    vector_available = False
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: c.execute(text("CREATE EXTENSION IF NOT EXISTS vector")))
        vector_available = True
    except Exception:
        pass  # pgvector not available; use Alembic (ARRAY fallback) instead of create_all

    if vector_available:
        try:
            async with engine.begin() as conn:
                await conn.run_sync(lambda c: Base.metadata.create_all(bind=c))
            logger.info("Database tables ensured (create_all on startup).")
        except Exception as e:
            logger.warning("create_all failed (%s), trying Alembic migration...", e)
            try:
                _run_alembic_upgrade()
                logger.info("Database tables created via Alembic migration.")
            except Exception as e2:
                logger.warning("Alembic migration also failed: %s", e2)
    else:
        # pgvector not available; create_all would fail on Vector columns — run Alembic only
        try:
            _run_alembic_upgrade()
            logger.info("Database tables created via Alembic migration (no pgvector).")
        except Exception as e:
            logger.warning("Alembic migration failed: %s", e)

    # Seed default event types + role packs
    try:
        async with AsyncSessionLocal() as db:
            events = SqlAlchemyEventTypeRepository(db)
            existing = await events.list_ordered_by_name()
            existing_slugs = {e.slug for e in existing}
            added = 0
            for name, slug, desc, pack_slug in DEFAULT_EVENT_TYPES:
                if slug in existing_slugs:
                    # Backfill default_role_pack_slug when missing
                    for e in existing:
                        if e.slug == slug and not getattr(e, "default_role_pack_slug", None):
                            e.default_role_pack_slug = pack_slug
                    continue
                await events.add(
                    EventType(
                        name=name,
                        slug=slug,
                        description=desc,
                        default_role_pack_slug=pack_slug,
                    )
                )
                added += 1
            await events.commit()
            if added:
                logger.info("Seeded %s event types.", added)

            packs = SqlAlchemyRolePackRepository(db)
            created = await RolePackService(packs).ensure_seeded()
            if created:
                logger.info("Seeded %s role packs.", created)
    except Exception as e:
        logger.warning("Could not seed event types / role packs: %s", e)

    yield

_docs = {} if not settings.HIDE_API_DOCS else {"docs_url": None, "redoc_url": None, "openapi_url": None}
app = FastAPI(title=settings.PROJECT_NAME, lifespan=lifespan, **_docs)

if not settings.ACCESS_ALLOWLIST_ENFORCED:
    # Local development: the UI runs on another port. The secure test host serves
    # UI and API from one origin, so no cross-origin access is opened there.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag", "x-etag"],
    )
app.middleware("http")(guard)


@app.exception_handler(Exception)
async def handle_unexpected(request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


@app.exception_handler(ProgrammingError)
async def handle_missing_table(request, exc: ProgrammingError):
    """Return clear 503 when DB tables are missing (e.g. alembic not run)."""
    err_str = str(getattr(exc, "orig", exc))
    if "does not exist" in err_str:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Service is starting up. Please try again shortly.",
            },
        )
    raise exc

app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(albums.router, prefix=f"{settings.API_V1_STR}/albums", tags=["albums"])
app.include_router(edits.router, prefix=f"{settings.API_V1_STR}/albums", tags=["edits"])
app.include_router(studio_uploads.router, prefix=settings.API_V1_STR, tags=["uploads"])
app.include_router(film_bridge.router, prefix=settings.API_V1_STR, tags=["film"])
app.include_router(video_studio.router, prefix=f"{settings.API_V1_STR}/video-studio", tags=["video-studio"])
app.include_router(render.router, prefix=f"{settings.API_V1_STR}/render", tags=["render"])
app.include_router(event_types.router, prefix=f"{settings.API_V1_STR}/event-types", tags=["event-types"])
app.include_router(templates.router, prefix=f"{settings.API_V1_STR}/templates", tags=["templates"])
app.include_router(images.router, prefix=f"{settings.API_V1_STR}/images", tags=["images"])
app.include_router(registration.router, prefix=f"{settings.API_V1_STR}/registration", tags=["registration"])
app.include_router(slot_rules.router, prefix=f"{settings.API_V1_STR}/slot-rules", tags=["slot-rules"])
app.include_router(slot_assignments.router, prefix=f"{settings.API_V1_STR}/slot-assignments", tags=["slot-assignments"])
app.include_router(role_packs.router, prefix=f"{settings.API_V1_STR}/role-packs", tags=["role-packs"])
app.include_router(template_sets.router, prefix=f"{settings.API_V1_STR}/template-sets", tags=["template-sets"])
app.include_router(
    admin_template_sets.router,
    prefix=f"{settings.API_V1_STR}/admin/template-sets",
    tags=["admin-template-sets"],
)
app.include_router(studio.router, prefix=settings.API_V1_STR, tags=["studio"])
app.include_router(activity.router, prefix=settings.API_V1_STR, tags=["activity"])
_drive_dir = Path(__file__).resolve().parent / "static" / "drive"
_drive_dir.mkdir(parents=True, exist_ok=True)
app.mount(f"{settings.API_V1_STR}/catalog/previews", StaticFiles(directory=_drive_dir), name="drive-previews")


@app.get("/")
async def root():
    return {"message": "Album Intelligence"}


@app.get("/health")
async def health_check():
    return {"status": "healthy"}
