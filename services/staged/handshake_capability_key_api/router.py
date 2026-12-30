"""HTTP surface for the handshake capability key breakdown."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import fetch_capability_key_counts

router = APIRouter(prefix="/api", tags=["handshake"])


class CapabilityKeyCount(BaseModel):
    capability: str
    reading_count: int
    server_count: int


class CapabilityKeysResponse(BaseModel):
    total_readings: int
    capability_keys: list[CapabilityKeyCount]


@router.get(
    "/handshake/capabilities",
    response_model=CapabilityKeysResponse,
)
def get_capability_keys(db: Session = Depends(get_session)) -> CapabilityKeysResponse:
    capability_keys = fetch_capability_key_counts(db)
    capability_keys = sorted(
        capability_keys,
        key=lambda item: (-int(item["reading_count"]), str(item["capability"])),
    )
    total_readings = db.scalar(select(func.count(McpHandshakeReading.id))) or 0
    return CapabilityKeysResponse(
        total_readings=int(total_readings),
        capability_keys=capability_keys,
    )


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    seeded_rows = [
        {
            "id": 1,
            "capabilities": {"tools": ["search"], "resources": ["docs"]},
            "init_status": 0,
            "read_date": datetime.now(timezone.utc),
            "server_id": "server-a",
        },
        {
            "id": 2,
            "capabilities": {"tools": ["search"], "prompts": ["summary"]},
            "init_status": 0,
            "read_date": datetime.now(timezone.utc),
            "server_id": "server-b",
        },
        {
            "id": 3,
            "capabilities": {"resources": ["docs"], "prompts": ["summary"]},
            "init_status": 0,
            "read_date": datetime.now(timezone.utc),
            "server_id": "server-a",
        },
        {
            "id": 4,
            "capabilities": {
                "tools": ["search"],
                "resources": ["docs"],
                "prompts": ["summary"],
            },
            "init_status": 0,
            "read_date": datetime.now(timezone.utc),
            "server_id": "server-c",
        },
    ]
    testing_session.add_all(McpHandshakeReading(**row) for row in seeded_rows)
    testing_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: testing_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/capabilities")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_readings"] == 4
        counts = {
            item["capability"]: item["reading_count"]
            for item in payload["capability_keys"]
        }
        assert counts["tools"] == 3

    print("PASS")