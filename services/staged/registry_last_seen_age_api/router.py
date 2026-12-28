from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_last_seen_age

router = APIRouter(prefix="/api/profile", tags=["registry-last-seen-age"])


class LastSeenAgeBand(BaseModel):
    label: str
    count: int
    pct: float


class RegistryLastSeenAgeResponse(BaseModel):
    total: int
    bands: list[LastSeenAgeBand]
    stale_servers: list[str]
    generated_at: str


@router.get(
    "/registry-last-seen-age",
    response_model=RegistryLastSeenAgeResponse,
)
def get_registry_last_seen_age(
    db: Session = Depends(get_session),
) -> RegistryLastSeenAgeResponse:
    result = registry_last_seen_age(db)
    return RegistryLastSeenAgeResponse(**result)