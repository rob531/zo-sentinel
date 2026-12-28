"""HTTP surface for registry publication package distribution."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import package_ecosystem_distribution

router = APIRouter(prefix="/api", tags=["registry-events"])


class PackageEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ecosystem: str
    package: str
    events: int
    servers: int
    last_published_at: datetime | None
    last_observed_at: datetime | None


class RegistryEventsPackagesResponse(BaseModel):
    packages: list[PackageEvent]
    total_events: int
    total_packages: int


@router.get(
    "/registry/events/packages",
    response_model=RegistryEventsPackagesResponse,
)
def get_registry_event_packages(
    ecosystem: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_session),
) -> RegistryEventsPackagesResponse:
    rows = package_ecosystem_distribution(
        db,
        ecosystem=ecosystem,
        limit=limit,
    )
    packages = [PackageEvent.model_validate(row) for row in rows]
    return RegistryEventsPackagesResponse(
        packages=packages,
        total_events=sum(item.events for item in packages),
        total_packages=len({item.package for item in packages}),
    )