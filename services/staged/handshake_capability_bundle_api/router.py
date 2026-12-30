"""HTTP surface for handshake capability bundle reads."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_capability_bundles

router = APIRouter(prefix="/api", tags=["handshake"])


class CapabilityBundleResponse(BaseModel):
    server_id: str
    protocol_version: str | None = None
    server_version: str | None = None
    capability_keys: list[str]
    capability_count: int
    tool_count: int | None = None
    source: str | None = None
    observed_at: datetime | None = None


class CapabilityBundlesResponse(BaseModel):
    bundles: list[CapabilityBundleResponse]


@router.get(
    "/handshake/capability-bundles",
    response_model=CapabilityBundlesResponse,
)
def capability_bundles(
    db: Session = Depends(get_session),
) -> CapabilityBundlesResponse:
    payload = get_capability_bundles(db)
    return CapabilityBundlesResponse(bundles=payload["bundles"])


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpHandshakeReading

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-one",
                    read_date="2026-01-01",
                    observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    protocol_version="1.0",
                    server_version="1.0.0",
                    capabilities={"z-tool": {}, "a-tool": {}},
                    tool_count=3,
                    source="older",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-one",
                    read_date="2026-01-02",
                    observed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
                    protocol_version="1.1",
                    server_version="1.1.0",
                    capabilities={"b-tool": {}, "a-tool": {}},
                    tool_count=7,
                    source="newer",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-two",
                    read_date="2026-01-03",
                    observed_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
                    protocol_version="2.0",
                    server_version="2.0.0",
                    capabilities={"c-tool": {}},
                    tool_count=2,
                    source="second",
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

    response = TestClient(test_app).get("/api/handshake/capability-bundles")
    assert response.status_code == 200
    bundles = response.json()["bundles"]
    assert len(bundles) == 2
    first = next(bundle for bundle in bundles if bundle["server_id"] == "server-one")
    assert first["tool_count"] == 7
    assert first["capability_keys"] == ["a-tool", "b-tool"]
    print("PASS")