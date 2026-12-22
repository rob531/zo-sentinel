"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import scan_backlog_by_source


router = APIRouter(prefix="/api", tags=["registry"])


class BacklogBySource(BaseModel):
    registry_source: str | None = None
    backlog_count: int
    oldest_last_scan: datetime | None = None
    never_scanned_count: int = 0


class ScanBacklogResponse(BaseModel):
    days: int
    backlog_total: int
    by_source: list[BacklogBySource]
    by_tier: dict[str, int]


@router.get("/registry/scan-backlog", response_model=ScanBacklogResponse)
def get_scan_backlog(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> ScanBacklogResponse:
    result = scan_backlog_by_source(db, days=days)
    return ScanBacklogResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base, McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestingSessionLocal = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="backlog-never-scanned",
                    name="never-scanned",
                    registry_source="source-a",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="backlog-stale",
                    name="stale",
                    registry_source="source-a",
                    risk_tier="high",
                    last_scanned=now - timedelta(days=31),
                ),
                McpServerRegistry(
                    server_id="backlog-fresh-1",
                    name="fresh-1",
                    registry_source="source-b",
                    risk_tier="low",
                    last_scanned=now - timedelta(days=2),
                ),
                McpServerRegistry(
                    server_id="backlog-fresh-2",
                    name="fresh-2",
                    registry_source="source-b",
                    risk_tier="medium",
                    last_scanned=now - timedelta(days=3),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    client = TestClient(test_app)
    response = client.get("/api/registry/scan-backlog", params={"days": 30})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["backlog_total"] == 2, payload
    assert sum(item["never_scanned_count"] for item in payload["by_source"]) == 1, payload
    print("PASS")