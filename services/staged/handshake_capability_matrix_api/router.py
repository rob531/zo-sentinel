"""router.py -- the service's HTTP surface.

Exposes ``router`` for service inclusion and delegates data access to the
relative ``logic`` module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import capability_matrix


router = APIRouter(
    prefix="/api/handshake/capability-matrix",
    tags=["handshake"],
)


class ProtocolVersionCount(BaseModel):
    protocol_version: str
    count: int


class CapabilityEntry(BaseModel):
    capability: str
    server_count: int
    protocol_versions: list[ProtocolVersionCount]


class CapabilityMatrixResponse(BaseModel):
    total_readings: int
    capability_count: int
    capabilities: list[CapabilityEntry]


@router.get("", response_model=CapabilityMatrixResponse)
def get_capability_matrix(
    db: Session = Depends(get_session),
) -> CapabilityMatrixResponse:
    return CapabilityMatrixResponse(**capability_matrix(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    test_db.add_all(
        [
            McpHandshakeReading(
                server_id="server-a",
                read_date=datetime.now(timezone.utc),
                protocol_version="1.0",
                capabilities={"streaming": True, "resources": True},
            ),
            McpHandshakeReading(
                server_id="server-b",
                read_date=datetime.now(timezone.utc),
                protocol_version="1.1",
                capabilities={"streaming": True, "tools": True},
            ),
            McpHandshakeReading(
                server_id="server-c",
                read_date=datetime.now(timezone.utc),
                protocol_version="1.0",
                capabilities={"tools": True},
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        return test_db

    that_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(that_app) as client:
            response = client.get("/api/handshake/capability-matrix")
            assert response.status_code == 200
            payload = response.json()
            assert payload["capability_count"] >= 2
            assert any(
                item["capability"] == "streaming"
                and item["server_count"] == 2
                for item in payload["capabilities"]
            )
        print("PASS")
    finally:
        test_db.close()
        test_engine.dispose()