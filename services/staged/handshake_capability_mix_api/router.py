"""router.py -- the service's HTTP surface.

Exposes `router` for the handshake capability mix API and delegates data access
to the service's relative logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import capability_mix

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class CapabilityMixEntry(BaseModel):
    source: str
    protocol_version: str | None = None
    handshakes: int
    capability_counts: dict[str, int]


class CapabilityMixResponse(BaseModel):
    total_handshakes: int
    by_source: list[CapabilityMixEntry]


@router.get("/capability-mix", response_model=CapabilityMixResponse)
def get_capability_mix(
    source: str,
    db: Session = Depends(get_session),
) -> CapabilityMixResponse:
    result = capability_mix(db, source)
    return CapabilityMixResponse(**result)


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
    McpHandshakeReading.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="registry-1",
                    read_date=datetime.now(timezone.utc),
                    protocol_version="2024-11-05",
                    source="REGISTRY_NAME",
                    capabilities={"tools": {}, "resources": {}},
                ),
                McpHandshakeReading(
                    server_id="registry-2",
                    read_date=datetime.now(timezone.utc),
                    protocol_version="2024-11-05",
                    source="REGISTRY_NAME",
                    capabilities={"tools": {}, "prompts": {}},
                ),
                McpHandshakeReading(
                    server_id="registry-3",
                    read_date=datetime.now(timezone.utc),
                    protocol_version="2024-11-05",
                    source="REGISTRY_NAME",
                    capabilities=None,
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get(
            "/api/handshake/capability-mix",
            params={"source": "REGISTRY_NAME"},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_handshakes"] == 3, payload
        counts = {
            entry["capability_counts"].get("tools", 0)
            for entry in payload["by_source"]
        }
        assert sum(counts) == 2, payload
        assert all(
            entry["handshakes"] == 3
            for entry in payload["by_source"]
        ), payload

    print("PASS")