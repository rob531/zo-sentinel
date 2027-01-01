"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the registry event type histogram endpoint. The session is
injected through the application database dependency and the query is delegated
to the service logic module.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import registry_type_histogram

router = APIRouter(prefix="/api", tags=["registry-events"])


class HistogramBucket(BaseModel):
    registry_type: str
    events: int
    servers: int


class HistogramResponse(BaseModel):
    total: int
    buckets: list[HistogramBucket]


def _response_from_logic(payload: Any) -> HistogramResponse:
    if isinstance(payload, dict):
        total = payload.get("total", 0)
        buckets = payload.get("buckets", [])
    else:
        total, buckets = payload

    return HistogramResponse(
        total=int(total),
        buckets=[
            HistogramBucket(
                registry_type=str(bucket["registry_type"]),
                events=int(bucket["events"]),
                servers=int(bucket["servers"]),
            )
            for bucket in buckets
        ],
    )


@router.get(
    "/registry-events/registry-type-histogram",
    response_model=HistogramResponse,
)
def get_registry_type_histogram(
    days: int = Query(default=30, ge=0, le=3650),
    db: Session = Depends(get_session),
) -> HistogramResponse:
    return _response_from_logic(registry_type_histogram(db, days=days))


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
    McpRegistryEvent.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpRegistryEvent(
            id=1,
            registry_name="registry-a",
            version="1.0.0",
            server_id="server-a",
            registry_type="npm",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=2,
            registry_name="registry-a",
            version="1.0.1",
            server_id="server-a",
            registry_type="npm",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=3,
            registry_name="registry-b",
            version="2.0.0",
            server_id="server-b",
            registry_type="pypi",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=4,
            registry_name="registry-c",
            version="3.0.0",
            server_id="server-c",
            registry_type="cargo",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=5,
            registry_name="registry-d",
            version="4.0.0",
            server_id="server-d",
            registry_type=None,
            observed_at=now,
        ),
        McpRegistryEvent(
            id=6,
            registry_name="registry-stale",
            version="5.0.0",
            server_id="server-stale",
            registry_type="npm",
            observed_at=now - timedelta(days=45),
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

    with TestClient(test_app) as client:
        response = client.get("/api/registry-events/registry-type-histogram")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 5, payload
        assert len(payload["buckets"]) == 4, payload
        assert sum(bucket["events"] for bucket in payload["buckets"]) == 5, payload
        buckets = {bucket["registry_type"]: bucket for bucket in payload["buckets"]}
        assert set(buckets) == {"npm", "pypi", "cargo", "UNKNOWN"}, payload
        assert buckets["npm"]["events"] == 2, payload
        assert buckets["pypi"]["events"] == 1, payload
        assert buckets["cargo"]["events"] == 1, payload
        assert buckets["UNKNOWN"]["events"] == 1, payload
        assert buckets["npm"]["servers"] == 1, payload
        assert buckets["pypi"]["servers"] == 1, payload
        assert buckets["cargo"]["servers"] == 1, payload
        assert buckets["UNKNOWN"]["servers"] == 1, payload

    print("PASS")