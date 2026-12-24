"""router.py -- the service's HTTP surface for handshake capability differences."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_capability_diff

router = APIRouter(prefix="/api", tags=["handshake-capability-diff"])


class CapabilityDiffResponse(BaseModel):
    server_id: str
    latest: dict[str, Any]
    previous: dict[str, Any]
    capability_added: list[str]
    capability_removed: list[str]
    changed_fields: list[str]


@router.get(
    "/handshake/capability-diff",
    response_model=CapabilityDiffResponse,
)
def capability_diff(
    server_id: str,
    db: Session = Depends(get_session),
) -> CapabilityDiffResponse:
    result = get_capability_diff(db, server_id)
    return CapabilityDiffResponse(**result)


if __name__ == "__main__":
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
    TestingSessionLocal = sessionmaker(bind=test_engine)

    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE mcp_handshake_readings (
                    server_id TEXT,
                    read_date TEXT,
                    init_status TEXT,
                    tools_status TEXT,
                    protocol_version TEXT,
                    server_version TEXT,
                    capabilities TEXT,
                    tool_count INTEGER,
                    tools_sha256 TEXT,
                    observed_at TEXT
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO mcp_handshake_readings (
                    server_id, read_date, init_status, tools_status,
                    protocol_version, server_version, capabilities,
                    tool_count, tools_sha256, observed_at
                ) VALUES (
                    :server_id, :read_date, :init_status, :tools_status,
                    :protocol_version, :server_version, :capabilities,
                    :tool_count, :tools_sha256, :observed_at
                )
                """
            ),
            [
                {
                    "server_id": "server-1",
                    "read_date": "2025-01-01T00:00:00Z",
                    "init_status": "ready",
                    "tools_status": "ready",
                    "protocol_version": "1.0",
                    "server_version": "1.0.0",
                    "capabilities": '{"a": true, "b": true}',
                    "tool_count": 4,
                    "tools_sha256": "sha-a",
                    "observed_at": "2025-01-01T00:00:00Z",
                },
                {
                    "server_id": "server-1",
                    "read_date": "2025-01-02T00:00:00Z",
                    "init_status": "ready",
                    "tools_status": "ready",
                    "protocol_version": "1.0",
                    "server_version": "1.1.0",
                    "capabilities": '{"b": true, "c": true}',
                    "tool_count": 5,
                    "tools_sha256": "sha-b",
                    "observed_at": "2025-01-02T00:00:00Z",
                },
            ],
        )

    def override_get_session():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/handshake/capability-diff",
        params={"server_id": "server-1"},
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["capability_added"] == ["c"]
    assert payload["capability_removed"] == ["a"]
    assert "tool_count" in payload["changed_fields"]
    print("PASS")