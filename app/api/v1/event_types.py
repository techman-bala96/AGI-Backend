"""Event types API — delegates to EventTypeService."""
from fastapi import APIRouter, Depends

from ...api.deps import RequireOwner, get_event_type_service
from ...schemas.album import EventTypeCreate, EventTypeResponse
from ...services.event_type_service import EventTypeService

router = APIRouter()


@router.get("/", response_model=list[EventTypeResponse])
async def list_event_types(svc: EventTypeService = Depends(get_event_type_service)):
    return await svc.list_all()


@router.get("/{event_type_id}", response_model=EventTypeResponse)
async def get_event_type(
    event_type_id: int,
    svc: EventTypeService = Depends(get_event_type_service),
):
    return await svc.get_by_id(event_type_id)


@router.post("/", response_model=EventTypeResponse)
async def create_event_type(
    payload: EventTypeCreate,
    current_user: RequireOwner,
    svc: EventTypeService = Depends(get_event_type_service),
):
    return await svc.create(payload)
