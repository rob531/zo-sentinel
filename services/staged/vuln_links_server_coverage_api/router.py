"""HTTP surface for vuln server coverage."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_server_coverage

router = APIRouter(prefix="/api/vuln", tags=["vuln"])


class ServerCoverageRow(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    link_count: int
    max_match_confidence: float | None = None
    distinct_advisory_count: int


class ServerCoverageResponse(BaseModel):
    total_servers: int
    servers: list[ServerCoverageRow]
    generated_at: str


@router.get("/server-coverage", response_model=ServerCoverageResponse)
def get_server_coverage_response(
    db: Session = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> ServerCoverageResponse:
    result = get_server_coverage(db, limit=limit, offset=offset)

    if isinstance(result, dict):
        total_servers = int(result["total_servers"])
        servers = result["servers"]
    else:
        servers, total_servers = result

    return ServerCoverageResponse(
        total_servers=int(total_servers),
        servers=[ServerCoverageRow(**row) for row in servers],
        generated_at=datetime.now(timezone.utc).isoformat(),
    )