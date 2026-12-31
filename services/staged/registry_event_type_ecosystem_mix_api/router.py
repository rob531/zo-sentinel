from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_registry_event_type_ecosystem_mix

router = APIRouter(
    prefix="/api/registry/events",
    tags=["registry-events"],
)


class RegistryTypeCount(BaseModel):
    registry_type: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    count: int


class RegistryNameCount(BaseModel):
    registry_name: str
    count: int


class RegistryEventTypeEcosystemMixResponse(BaseModel):
    registry_type: str | None
    total_events: int
    distinct_servers: int
    events_without_host: int
    latest_published_at: str | None
    by_registry_type: list[RegistryTypeCount]
    by_ecosystem: list[EcosystemCount]
    by_registry_name: list[RegistryNameCount]


@router.get(
    "/type-mix",
    response_model=RegistryEventTypeEcosystemMixResponse,
)
def get_registry_event_type_ecosystem_mix_endpoint(
    registry_type: str | None = None,
    db: Session = Depends(get_session),
) -> RegistryEventTypeEcosystemMixResponse:
    result = get_registry_event_type_ecosystem_mix(db, registry_type)
    return RegistryEventTypeEcosystemMixResponse(**result)