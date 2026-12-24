"""HTTP surface for the handshake capability profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import capability_profile

router = APIRouter(prefix="/api", tags=["handshake-capability-profile"])


class ProtocolVersionCount(BaseModel):
    protocol_version: str
    count: int


class CapabilityFrequency(BaseModel):
    capability: str
    count: int


class ToolCountStats(BaseModel):
    min: int
    median: float
    max: int
    avg: float


class WwwAuthCoverage(BaseModel):
    with_auth: int
    total: int
    ratio: float


class CapabilityProfileResponse(BaseModel):
    days: int
    protocol_versions: list[ProtocolVersionCount]
    capability_frequency: list[CapabilityFrequency]
    tool_count: ToolCountStats
    www_auth_coverage: WwwAuthCoverage


@router.get(
    "/handshake/capability-profile",
    response_model=CapabilityProfileResponse,
)
def get_capability_profile(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> CapabilityProfileResponse:
    profile = capability_profile(db, days=days)
    return CapabilityProfileResponse(**profile)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE mcp_handshake_readings (
                    server_id TEXT NOT NULL,
                    protocol_version TEXT NOT NULL,
                    capabilities TEXT,
                    tool_count INTEGER,
                    www_auth TEXT,
                    observed_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        now = datetime.now(timezone.utc)
        connection.execute(
            text(
                """
                INSERT INTO mcp_handshake_readings
                    (server_id, protocol_version, capabilities, tool_count, www_auth, observed_at)
                VALUES
                    (:server_id, :protocol_version, :capabilities, :tool_count, :www_auth, :observed_at)
                """
            ),
            [
                {
                    "server_id": "server-1",
                    "protocol_version": "2024-11-05",
                    "capabilities": '{"tools": true, "resources": true}',
                    "tool_count": 4,
                    "www_auth": "Bearer token",
                    "observed_at": now - timedelta(days=1),
                },
                {
                    "server_id": "server-2",
                    "protocol_version": "2025-03-26",
                    "capabilities": '{"tools": true, "prompts": true}',
                    "tool_count": 8,
                    "www_auth": None,
                    "observed_at": now - timedelta(days=1),
                },
                {
                    "server_id": "server-3",
                    "protocol_version": "2024-11-05",
                    "capabilities": '{"tools": true}',
                    "tool_count": 12,
                    "www_auth": None,
                    "observed_at": now - timedelta(days=2),
                },
            ],
        )

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/handshake/capability-profile",
        params={"days": 7},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["protocol_versions"]) >= 2
    assert any(
        item["capability"] == "tools" and item["count"] == 3
        for item in payload["capability_frequency"]
    )
    assert 0 <= payload["www_auth_coverage"]["ratio"] <= 1
    print("PASS")