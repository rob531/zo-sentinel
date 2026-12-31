"""HTTP surface for the server observation-window gap service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import observation_window_gap

router = APIRouter(prefix="/api", tags=["server-observation-window-gap"])


@router.get("/registry/observation-window")
def get_observation_window_gap(
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_session),
):
    return observation_window_gap(db, limit=limit)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()

    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpServerRegistry(
                server_id="window-gap-1",
                first_seen=now - timedelta(days=10),
                last_seen=now - timedelta(days=2),
            ),
            McpServerRegistry(
                server_id="window-gap-2",
                first_seen=now - timedelta(days=5),
                last_seen=now - timedelta(days=5),
            ),
            McpServerRegistry(
                server_id="window-gap-3",
                first_seen=now - timedelta(days=120),
                last_seen=now - timedelta(days=100),
            ),
        ]
    )
    session.commit()

    def override_get_session():
        return session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/observation-window")
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["total_servers"] == 3
    equal_window = next(
        server
        for server in payload["servers"]
        if server["server_id"] == "window-gap-2"
    )
    assert equal_window["gap_days"] == 0
    print("PASS")
    session.close()
    engine.dispose()