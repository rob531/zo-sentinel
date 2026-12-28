"""HTTP surface for MCP handshake initialization and tools health."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import handshake_init_status_health

router = APIRouter(prefix="/api", tags=["mcp-handshake"])


class HandshakeHealthResponse(BaseModel):
    days: int
    total_servers: int
    init_ok: int
    init_failed: int
    init_failure_rate: float
    tools_ok: int
    tools_failed: int
    by_protocol: list[dict[str, int | str]]


@router.get("/handshake/health", response_model=HandshakeHealthResponse)
def get_handshake_health(
    days: int = 30,
    db: Session = Depends(get_session),
) -> HandshakeHealthResponse:
    result = handshake_init_status_health(db, days)
    return HandshakeHealthResponse(**result)