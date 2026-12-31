"""HTTP surface for registry-versus-handshake server name mismatch detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry  # noqa: F401

from .logic import registry_handshake_name_mismatch

router = APIRouter(prefix="/api/registry", tags=["registry"])


class RegistrySourceSummary(BaseModel):
    registry_source: str
    compared: int
    mismatched: int


class RegistryNameMismatch(BaseModel):
    server_id: str
    registry_name: str
    handshake_name: str
    registry_source: str
    observed_at: str


class RegistryHandshakeNameMismatchResponse(BaseModel):
    servers_compared: int
    mismatch_count: int
    mismatch_rate: float
    by_registry_source: list[RegistrySourceSummary]
    mismatches: list[RegistryNameMismatch]


@router.get(
    "/handshake-name-mismatch",
    response_model=RegistryHandshakeNameMismatchResponse,
)
def get_registry_handshake_name_mismatch(
    db: Session = Depends(get_session),
) -> RegistryHandshakeNameMismatchResponse:
    result = registry_handshake_name_mismatch(db)
    return RegistryHandshakeNameMismatchResponse.model_validate(result)