"""HTTP surface for capability flag profiling."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import compute_capability_profile

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class CapabilityProfileEntry(BaseModel):
    key: str
    readings: int
    servers: int
    pct_of_readings: float


class CapabilityProfileResponse(BaseModel):
    days: int
    capabilities: list[CapabilityProfileEntry]
    readings_scanned: int
    readings_without_capabilities: int


@router.get("/capability-flags", response_model=CapabilityProfileResponse)
def get_capability_flags(
    days: int = Query(default=30, ge=1),
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> CapabilityProfileResponse:
    cutoff = date.today() - timedelta(days=days)
    statement = (
        select(McpHandshakeReading)
        .where(McpHandshakeReading.read_date >= cutoff)
        .order_by(McpHandshakeReading.read_date.desc())
        .limit(limit)
    )
    readings = db.execute(statement).scalars().all()
    rows = [
        {
            "server_id": reading.server_id,
            "capabilities": reading.capabilities,
        }
        for reading in readings
    ]
    profile = compute_capability_profile(rows)
    return CapabilityProfileResponse(
        days=days,
        capabilities=profile["capabilities"],
        readings_scanned=profile["readings_scanned"],
        readings_without_capabilities=profile["readings_without_capabilities"],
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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id=101,
                    read_date=date.today(),
                    capabilities={"tools": {}, "logging": {}},
                ),
                McpHandshakeReading(
                    id=2,
                    server_id=102,
                    read_date=date.today(),
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    id=3,
                    server_id=103,
                    read_date=date.today(),
                    capabilities=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/capability-flags")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert "capabilities" in payload
        assert payload["readings_scanned"] == 3
        assert payload["readings_without_capabilities"] == 1
        tools = next(entry for entry in payload["capabilities"] if entry["key"] == "tools")
        assert tools["readings"] == 2

    print("PASS")