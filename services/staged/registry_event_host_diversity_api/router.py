"""HTTP surface for registry event host-diversity reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import host_diversity

router = APIRouter(prefix="/api", tags=["registry-events"])


class RegistryDiversity(BaseModel):
    registry_name: str
    events: int
    distinct_hosts: int
    distinct_packages: int
    distinct_servers: int
    top_host: str
    top_host_events: int


class HostDiversityResponse(BaseModel):
    registries: list[RegistryDiversity]


@router.get(
    "/registry-events/host-diversity",
    response_model=HostDiversityResponse,
)
def get_host_diversity(db: Session = Depends(get_session)) -> HostDiversityResponse:
    return HostDiversityResponse(**host_diversity(db))