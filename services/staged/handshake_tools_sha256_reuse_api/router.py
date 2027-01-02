"""HTTP surface for handshake tools_sha256 reuse analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import find_reused_tools_hashes

router = APIRouter(prefix="/api", tags=["handshake"])


class ReusedHash(BaseModel):
    tools_sha256: str
    server_count: int
    server_ids: list[str]
    total_readings: int


class ReuseSummary(BaseModel):
    distinct_hashes: int
    reused_hashes: int
    servers_with_shared_tools: int


class ProtocolReuse(BaseModel):
    protocol_version: str | None
    reused_hashes: int


class ToolsSha256ReuseResponse(BaseModel):
    reused_hashes: list[ReusedHash]
    summary: ReuseSummary
    by_protocol: list[ProtocolReuse]


@router.get(
    "/handshake/tools-sha256-reuse",
    response_model=ToolsSha256ReuseResponse,
)
def get_tools_sha256_reuse(
    db: Session = Depends(get_session),
) -> ToolsSha256ReuseResponse:
    payload = find_reused_tools_hashes(db)
    return ToolsSha256ReuseResponse.model_validate(payload)