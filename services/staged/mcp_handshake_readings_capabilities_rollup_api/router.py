"""HTTP surface for MCP handshake capabilities rollups."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import capabilities_rollup

router = APIRouter(prefix="/api/handshakes", tags=["handshakes"])


class CapabilityRollup(BaseModel):
    capability: str
    reading_count: int
    server_count: int


class CapabilitiesRollupResponse(BaseModel):
    capabilities: list[CapabilityRollup]
    total_readings: int
    failed_init_count: int


@router.get(
    "/capabilities-rollup",
    response_model=CapabilitiesRollupResponse,
)
def get_capabilities_rollup(
    db: Session = Depends(get_session),
) -> CapabilitiesRollupResponse:
    return CapabilitiesRollupResponse(**capabilities_rollup(db))


if __name__ == "__main__":
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestingSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-1",
                    read_date=datetime.now(timezone.utc),
                    init_status=200,
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    server_id="server-2",
                    read_date=datetime.now(timezone.utc),
                    init_status=200,
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    server_id="server-3",
                    read_date=datetime.now(timezone.utc),
                    init_status=200,
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    server_id="server-4",
                    read_date=datetime.now(timezone.utc),
                    init_status=500,
                    capabilities={"resources": {}, "prompts": {}},
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshakes/capabilities-rollup")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 4
    assert payload["failed_init_count"] == 1
    tools = next(item for item in payload["capabilities"] if item["capability"] == "tools")
    assert tools["reading_count"] == 3
    print("PASS")