"""Event types API: GET for all; POST create for Owner only (Page 1)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...db.session import get_db
from ...models.models import EventType
from ...schemas.album import EventTypeResponse, EventTypeCreate
from ...api.deps import RequireOwner

router = APIRouter()


@router.get("/", response_model=list[EventTypeResponse])
async def list_event_types(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EventType).order_by(EventType.name))
    types = result.scalars().all()
    return types


@router.get("/{event_type_id}", response_model=EventTypeResponse)
async def get_event_type(event_type_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EventType).where(EventType.id == event_type_id))
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Event type not found")
    return row


@router.post("/", response_model=EventTypeResponse)
async def create_event_type(
    payload: EventTypeCreate,
    current_user: RequireOwner,
    db: AsyncSession = Depends(get_db),
):
    """Owner only: create event type (e.g. Wedding, Engagement, Baby Shower)."""
    obj = EventType(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
    )
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj
