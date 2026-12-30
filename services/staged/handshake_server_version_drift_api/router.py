"""HTTP surface for server version drift analysis."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_server_version_drift

router = APIRouter(
    prefix="/api/handshake/server-version-drift",
    tags=["handshake"],
)


class ServerVersionObservation(BaseModel):
    server_version: str
    last_seen: datetime | None
    observations: int


class ServerVersionDrift(BaseModel):
    server_id: str
    registry_name: str | None
    versions: list[ServerVersionObservation]
    distinct_versions: int
    drift_detected: bool
    version_span_days: int


class ServerVersionDriftSummary(BaseModel):
    servers_with_versions: int
    servers_with_drift: int
    drift_rate: float
    unversioned_servers: int


class ServerVersionDriftResponse(BaseModel):
    servers: list[ServerVersionDrift]
    summary: ServerVersionDriftSummary


@router.get("", response_model=ServerVersionDriftResponse)
def get_server_version_drift_endpoint(
    db: Session = Depends(get_session),
) -> ServerVersionDriftResponse:
    payload = get_server_version_drift(db)
    return ServerVersionDriftResponse.model_validate(payload)