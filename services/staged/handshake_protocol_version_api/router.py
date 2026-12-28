"""HTTP surface for the handshake protocol-version distribution API."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import protocol_version_distribution

router = APIRouter(prefix="/api", tags=["handshake"])


class ProtocolVersionEntry(BaseModel):
    protocol_version: str
    count: int
    failed_init_count: int
    avg_tool_count: float


class ProtocolVersionResponse(BaseModel):
    total_readings: int
    versions: list[ProtocolVersionEntry]


@router.get(
    "/handshake/protocol-versions",
    response_model=ProtocolVersionResponse,
)
def get_protocol_versions(db: Session = Depends(get_session)) -> ProtocolVersionResponse:
    distribution = protocol_version_distribution(db)
    return ProtocolVersionResponse(**distribution)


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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version="v1",
                    init_status=0,
                    tool_count=2,
                ),
                McpHandshakeReading(
                    id=2,
                    server_id=1,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version="v1",
                    init_status=1,
                    tool_count=4,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id=2,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version="v1",
                    init_status=0,
                    tool_count=6,
                ),
                McpHandshakeReading(
                    id=4,
                    server_id=2,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version="v2",
                    init_status=0,
                    tool_count=3,
                ),
                McpHandshakeReading(
                    id=5,
                    server_id=3,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version="v2",
                    init_status=1,
                    tool_count=5,
                ),
                McpHandshakeReading(
                    id=6,
                    server_id=3,
                    read_date=datetime.now(timezone.utc),
                    observed_at=datetime.now(timezone.utc),
                    protocol_version=None,
                    init_status=0,
                    tool_count=1,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/protocol-versions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 6
    assert any(entry["count"] == 3 for entry in payload["versions"])
    assert any(
        entry["protocol_version"] == "unknown" and entry["count"] == 1
        for entry in payload["versions"]
    )
    print("PASS")