"""HTTP surface for the registry event registry-type mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_type_mix

router = APIRouter(
    prefix="/api/registry-events",
    tags=["registry-events"],
)


class RegistryTypeMixItem(BaseModel):
    registry_type: str | None
    rows: int
    servers: int
    ecosystems: int
    last_observed_at: str | None


class RegistryTypeMixResponse(BaseModel):
    total: int
    types: list[RegistryTypeMixItem]


@router.get("/registry-type-mix", response_model=RegistryTypeMixResponse)
def get_registry_type_mix(
    db: Session = Depends(get_session),
) -> RegistryTypeMixResponse:
    mixes = registry_type_mix(db)
    return RegistryTypeMixResponse(
        total=sum(item["rows"] for item in mixes),
        types=mixes,
    )