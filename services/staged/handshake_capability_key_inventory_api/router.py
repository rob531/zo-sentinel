"""HTTP surface for the handshake capability inventory service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import capability_key_inventory

router = APIRouter(prefix="/api", tags=["handshake"])


class ProtocolVersionCount(BaseModel):
    protocol_version: str | None
    readings: int


class CapabilityKeyCount(BaseModel):
    key: str
    count: int


class CapabilityInventoryResponse(BaseModel):
    total_readings: int
    distinct_servers: int
    distinct_protocol_versions: int
    by_protocol_version: list[ProtocolVersionCount]
    capability_keys: list[CapabilityKeyCount]
    www_auth_count: int
    init_success_ratio: float
    tools_success_ratio: float


@router.get(
    "/handshake/capability-inventory",
    response_model=CapabilityInventoryResponse,
)
def get_capability_inventory(
    db: Session = Depends(get_session),
) -> CapabilityInventoryResponse:
    return CapabilityInventoryResponse.model_validate(capability_key_inventory(db))