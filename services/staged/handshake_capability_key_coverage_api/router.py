"""HTTP surface for handshake capability-key coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import capability_key_coverage

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class CapabilityCoverageResponse(BaseModel):
    key: str
    rows: int
    servers: int


class CapabilityKeyCoverageResponse(BaseModel):
    total_rows: int
    coverage: list[CapabilityCoverageResponse]
    unknown_key_count: int
    servers_with_empty_capabilities: int


@router.get(
    "/capability-key-coverage",
    response_model=CapabilityKeyCoverageResponse,
)
def get_capability_key_coverage(
    db: Session = Depends(get_session),
) -> CapabilityKeyCoverageResponse:
    payload = capability_key_coverage(db)
    return CapabilityKeyCoverageResponse(**payload)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpHandshakeReading

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="coverage-server-1",
                    read_date=datetime.now(timezone.utc),
                    capabilities={"tools": {}, "resources": {}},
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="coverage-server-2",
                    read_date=datetime.now(timezone.utc),
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="coverage-server-3",
                    read_date=datetime.now(timezone.utc),
                    capabilities=None,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/capability-key-coverage")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_rows"] == 3, payload
        tools = next(item for item in payload["coverage"] if item["key"] == "tools")
        assert tools["rows"] == 2, payload
        assert tools["servers"] == 2, payload
        assert payload["unknown_key_count"] == 0, payload

    print("PASS")