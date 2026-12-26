"""FastAPI dependency injection: wire session → repository → service (DIP)."""
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.repositories.template_repository import SqlAlchemyTemplateRepository
from app.services.template_service import TemplateService


def get_template_repository(
    db: AsyncSession = Depends(get_db),
) -> SqlAlchemyTemplateRepository:
    return SqlAlchemyTemplateRepository(db)


def get_template_service(
    db: AsyncSession = Depends(get_db),
    repo: SqlAlchemyTemplateRepository = Depends(get_template_repository),
) -> TemplateService:
    return TemplateService(session=db, templates=repo)
