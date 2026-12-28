from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import expiry_window

router = APIRouter(prefix="/api", tags=["mcp-attestations"])


class ExpiryWindowCount(BaseModel):
    window: str
    count: int


class ServerExpiringSoon(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    expires_at: str


class ExpiryWindowResponse(BaseModel):
    days: int
    windows: list[ExpiryWindowCount]
    servers_expiring_soon: list[ServerExpiringSoon]
    total: int


@router.get(
    "/attestations/expiry-window",
    response_model=ExpiryWindowResponse,
)
def get_attestation_expiry_window(
    days: int = Query(default=30, ge=0, le=3650),
    db: Session = Depends(get_session),
) -> ExpiryWindowResponse:
    result = expiry_window(db, days)
    return ExpiryWindowResponse.model_validate(result)