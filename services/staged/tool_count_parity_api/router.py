"""HTTP surface for the tool-count parity service."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import count_parity as _count_parity
except ImportError:
    try:
        from .logic import tool_count_parity as _count_parity
    except ImportError:
        from .logic import count_tool_parity as _count_parity


router = APIRouter(prefix="/api/tools", tags=["tool-count-parity"])


class ServerToolParity(BaseModel):
    server_id: str
    observed_tool_count: int
    snapshot_tool_count: int
    delta: int
    parity: str


class ToolCountParityResponse(BaseModel):
    days: int
    servers: list[ServerToolParity]
    mismatched_count: int
    server_count: int


@router.get("/count-parity", response_model=ToolCountParityResponse)
def get_tool_count_parity(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> ToolCountParityResponse:
    result: Any = _count_parity(db, days)

    if isinstance(result, dict):
        server_rows = result.get("servers", [])
    else:
        server_rows = result

    servers = [ServerToolParity(**row) for row in server_rows]
    mismatched_count = sum(server.parity != "equal" for server in servers)

    return ToolCountParityResponse(
        days=days,
        servers=servers,
        mismatched_count=mismatched_count,
        server_count=len(servers),
    )