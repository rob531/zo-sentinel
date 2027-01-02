"""HTTP surface for the handshake capabilities key inventory API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry  # noqa: F401

from .logic import capabilities_key_inventory

router = APIRouter(prefix="/api", tags=["handshake"])


class CapabilityKey(BaseModel):
    key: str
    reading_count: int
    server_count: int
    first_seen: str | None = None
    last_seen: str | None = None


class CapabilitiesKeyInventoryResponse(BaseModel):
    keys: list[CapabilityKey]
    total_keys: int
    total_readings: int
    readings_without_capabilities: int
    window_days: int


@router.get(
    "/handshake/capabilities-keys",
    response_model=CapabilitiesKeyInventoryResponse,
)
def get_capabilities_keys(
    db: Session = Depends(get_session),
) -> CapabilitiesKeyInventoryResponse:
    return CapabilitiesKeyInventoryResponse.model_validate(
        capabilities_key_inventory(db)
    )