"""HTTP surface for MCP handshake TOOLS status health."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_tools_status_health

router = APIRouter(prefix="/api", tags=["mcp-handshake"])


class ProtocolVersionCount(BaseModel):
    version: str | None
    count: int


class ToolsStatusHealthResponse(BaseModel):
    by_status: dict[str, int]
    success_rate: float
    total_readings: int
    protocol_versions: list[ProtocolVersionCount]


@router.get(
    "/handshake/tools-status-health",
    response_model=ToolsStatusHealthResponse,
)
def tools_status_health(
    db: Session = Depends(get_session),
) -> ToolsStatusHealthResponse:
    result = get_tools_status_health(db)
    return ToolsStatusHealthResponse(
        by_status=result["by_status"],
        success_rate=result["success_rate"],
        total_readings=result["total_readings"],
        protocol_versions=[
            ProtocolVersionCount(
                version=item["version"],
                count=item["count"],
            )
            for item in result["protocol_versions"]
        ],
    )