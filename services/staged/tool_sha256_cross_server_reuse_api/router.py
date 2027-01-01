"""Read-only API surface for cross-server MCP tool SHA-256 reuse."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import compute_tool_sha256_reuse

router = APIRouter(prefix="/api/tools", tags=["tools", "supply-chain"])


class ReuseSeriesItem(BaseModel):
    tool_sha256: str
    tool_name: str
    server_count: int
    servers: list[str]
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class Sha256ReuseResponse(BaseModel):
    days: int
    generated_at: datetime
    reused_sha_count: int
    reused_tool_count: int
    series: list[ReuseSeriesItem]


@router.get("/sha256-reuse", response_model=Sha256ReuseResponse)
def get_sha256_reuse(
    days: int = Query(30, ge=1),
    limit: int = Query(50, ge=1),
    db: Session = Depends(get_session),
) -> Sha256ReuseResponse:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = select(
        McpToolListSnapshot.server_id,
        McpToolListSnapshot.tool_name,
        McpToolListSnapshot.tool_sha256,
        McpToolListSnapshot.observed_at,
    ).where(
        McpToolListSnapshot.observed_at >= cutoff,
        McpToolListSnapshot.tool_sha256.is_not(None),
    )

    rows = [tuple(row) for row in db.execute(statement).all()]
    result: dict[str, Any] = compute_tool_sha256_reuse(rows)

    series = list(result.get("series") or [])
    series.sort(
        key=lambda item: (
            -int(item.get("server_count", 0)),
            str(item.get("tool_sha256", "")),
        )
    )
    series = series[:limit]

    generated_at = result.get("generated_at") or datetime.now(timezone.utc)
    return Sha256ReuseResponse(
        days=days,
        generated_at=generated_at,
        reused_sha_count=int(result.get("reused_sha_count", 0)),
        reused_tool_count=int(result.get("reused_tool_count", 0)),
        series=series,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestSession() as test_db:
        test_db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="shared_tool",
                    tool_sha256="abc123",
                    observed_at=now,
                    read_date=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    tool_name="shared_tool",
                    tool_sha256="abc123",
                    observed_at=now,
                    read_date=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-c",
                    tool_name="unique_tool",
                    tool_sha256="def456",
                    observed_at=now,
                    read_date=now,
                ),
            ]
        )
        test_db.commit()

        def override_get_session():
            yield test_db

        test_app = FastAPI()
        test_app.dependency_overrides[get_session] = override_get_session
        test_app.include_router(router)

        response = TestClient(test_app).get("/api/tools/sha256-reuse")
        assert response.status_code == 200
        payload = response.json()
        assert payload["reused_sha_count"] == 1
        shared = next(
            item for item in payload["series"] if item["tool_sha256"] == "abc123"
        )
        assert shared["server_count"] == 2
        assert set(shared["servers"]) == {"server-a", "server-b"}

    print("PASS")