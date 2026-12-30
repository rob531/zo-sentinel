from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import tool_count_buckets

router = APIRouter(prefix="/api", tags=["mcp-handshake"])


class ToolCountBucket(BaseModel):
    bucket: str
    readings: int
    servers: int


class ToolCountBucketsResponse(BaseModel):
    total_readings: int
    buckets: list[ToolCountBucket]


@router.get(
    "/handshake/tool-count-buckets",
    response_model=ToolCountBucketsResponse,
)
def get_tool_count_buckets(
    days: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_session),
) -> ToolCountBucketsResponse:
    result = tool_count_buckets(db, days=days)

    if isinstance(result, dict):
        total_readings = int(result["total_readings"])
        buckets = result["buckets"]
    else:
        buckets = result
        total_readings = sum(int(bucket["readings"]) for bucket in buckets)

    return ToolCountBucketsResponse(
        total_readings=total_readings,
        buckets=[ToolCountBucket(**bucket) for bucket in buckets],
    )


if __name__ == "__main__":
    route = next(
        route
        for route in router.routes
        if getattr(route, "path", None) == "/api/handshake/tool-count-buckets"
    )
    assert route.methods == {"GET"}
    print("PASS")