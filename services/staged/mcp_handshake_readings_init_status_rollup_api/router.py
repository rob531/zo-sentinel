"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import init_status_rollup

router = APIRouter(prefix="/api", tags=["mcp-handshake-readings"])


class InitStatusBucket(BaseModel):
    init_status: int | None
    server_count: int
    sample_count: int
    first_seen: datetime | None
    last_seen: datetime | None


class InitStatusRollupResponse(BaseModel):
    buckets: list[InitStatusBucket]


@router.get(
    "/handshake/init-status-rollup",
    response_model=InitStatusRollupResponse,
)
def get_init_status_rollup(
    db: Session = Depends(get_session),
) -> InitStatusRollupResponse:
    result: Any = init_status_rollup(db)
    if isinstance(result, dict):
        buckets = result.get("buckets", [])
    else:
        buckets = result
    return InitStatusRollupResponse(buckets=buckets)


if __name__ == "__main__":
    from datetime import timezone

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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="server-200",
                    read_date=now,
                    init_status=200,
                    observed_at=now,
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="server-500",
                    read_date=now,
                    init_status=500,
                    observed_at=now,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="server-none",
                    read_date=now,
                    init_status=None,
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/init-status-rollup")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["buckets"]) == 3, payload
    assert any(
        bucket["init_status"] == 200 and bucket["server_count"] == 1
        for bucket in payload["buckets"]
    ), payload
    print("PASS")