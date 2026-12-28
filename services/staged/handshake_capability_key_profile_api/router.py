"""HTTP surface for the MCP capability key profile service."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import compute_capability_key_profile

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class CapabilityKeyCount(BaseModel):
    key: str
    server_count: int
    pct: float


class CapabilityKeyProfileResponse(BaseModel):
    total_servers: int
    keys: list[CapabilityKeyCount]
    generated_at: str


@router.get(
    "/capability-key-profile",
    response_model=CapabilityKeyProfileResponse,
)
def get_capability_key_profile(
    db: Session = Depends(get_session),
) -> CapabilityKeyProfileResponse:
    rows = db.scalars(select(McpHandshakeReading)).all()
    return CapabilityKeyProfileResponse(**compute_capability_key_profile(rows))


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
    McpHandshakeReading.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=date.today(),
                    server_id="server-1",
                    capabilities={"tools": {}, "resources": {}},
                    tool_count=3,
                    observed_at=datetime.now(timezone.utc),
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=date.today(),
                    server_id="server-2",
                    capabilities={"tools": {}},
                    tool_count=1,
                    observed_at=datetime.now(timezone.utc),
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=date.today(),
                    server_id="server-3",
                    capabilities=None,
                    tool_count=0,
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/capability-key-profile")
    assert response.status_code == 200
    payload = response.json()
    tools = next(item for item in payload["keys"] if item["key"] == "tools")
    assert tools["server_count"] == 2
    print("PASS")