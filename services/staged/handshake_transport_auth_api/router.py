from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

try:
    from .logic import summarize_handshake_auth_posture as _summarize_posture
except ImportError:
    try:
        from .logic import handshake_auth_posture as _summarize_posture
    except ImportError:
        from .logic import get_handshake_auth_posture as _summarize_posture

router = APIRouter(prefix="/api", tags=["handshake_transport_auth_api"])


class ProtocolVersionCount(BaseModel):
    protocol_version: str | None
    count: int


class ToolCountStats(BaseModel):
    min: int | None
    max: int | None
    avg: float | None


class HandshakeAuthPostureResponse(BaseModel):
    total_readings: int
    init_failures: int
    tools_failures: int
    www_auth_present: int
    www_auth_absent: int
    protocol_versions: list[ProtocolVersionCount]
    tool_count: ToolCountStats
    generated_at: datetime


@router.get(
    "/handshakes/auth-posture",
    response_model=HandshakeAuthPostureResponse,
)
def get_handshake_auth_posture(
    db: Session = Depends(get_session),
) -> HandshakeAuthPostureResponse:
    summary: dict[str, Any] = _summarize_posture(db)
    return HandshakeAuthPostureResponse.model_validate(summary)