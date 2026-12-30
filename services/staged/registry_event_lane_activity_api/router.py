"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import lane_activity

router = APIRouter(prefix="/api/registry/events", tags=["registry-events"])


class RegistryLaneActivity(BaseModel):
    registry_name: str
    event_count: int
    distinct_servers: int
    last_published_at: str | None


class EcosystemLaneActivity(BaseModel):
    ecosystem: str
    event_count: int


class LaneActivitySeriesPoint(BaseModel):
    date: str
    count: int


class LaneActivityResponse(BaseModel):
    days: int
    registries: list[RegistryLaneActivity]
    ecosystems: list[EcosystemLaneActivity]
    series: list[LaneActivitySeriesPoint]


@router.get("/lane-activity", response_model=LaneActivityResponse)
def get_lane_activity(
    days: int = Query(default=14, ge=1),
    db: Session = Depends(get_session),
) -> LaneActivityResponse:
    result = lane_activity(db, days=days)
    return LaneActivityResponse(
        days=result["days"],
        registries=[RegistryLaneActivity(**item) for item in result["registries"]],
        ecosystems=[EcosystemLaneActivity(**item) for item in result["ecosystems"]],
        series=[LaneActivitySeriesPoint(**item) for item in result["series"]],
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpRegistryEvent(
            id=1,
            registry_name="registry-alpha",
            version="1.0.0",
            server_id="server-1",
            published_at=now - timedelta(days=1),
            remote_host="alpha.example",
            remote_path="/alpha",
            registry_type="npm",
            ecosystem="npm",
            package="alpha",
            source="registry",
            observed_at=now - timedelta(days=1),
        ),
        McpRegistryEvent(
            id=2,
            registry_name="registry-alpha",
            version="1.0.1",
            server_id="server-2",
            published_at=now - timedelta(hours=2),
            remote_host="alpha.example",
            remote_path="/alpha",
            registry_type="npm",
            ecosystem="npm",
            package="alpha",
            source="registry",
            observed_at=now - timedelta(hours=2),
        ),
        McpRegistryEvent(
            id=3,
            registry_name="registry-beta",
            version="2.0.0",
            server_id="server-3",
            published_at=now,
            remote_host="beta.example",
            remote_path="/beta",
            registry_type="pypi",
            ecosystem="pypi",
            package="beta",
            source="registry",
            observed_at=now,
        ),
    ]

    with TestSession() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/events/lane-activity?days=2")
    assert response.status_code == 200
    payload = response.json()
    assert payload["registries"]
    assert any(
        item["registry_name"] == "registry-alpha" and item["event_count"] == 2
        for item in payload["registries"]
    )
    assert len(payload["series"]) == 2
    print("PASS")