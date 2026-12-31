from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv-now",
                read_date=now,
                tool_name="tool_now",
                source="acceptance",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv-3d",
                read_date=now - timedelta(days=3),
                tool_name="tool_3d",
                source="acceptance",
                observed_at=now - timedelta(days=3),
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv-20d",
                read_date=now - timedelta(days=20),
                tool_name="tool_20d",
                source="acceptance",
                observed_at=now - timedelta(days=20),
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv-90d",
                read_date=now - timedelta(days=90),
                tool_name="tool_90d",
                source="acceptance",
                observed_at=now - timedelta(days=90),
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/tools/observation-age?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["servers_observed"] == 4, body
    assert abs(body["stale_rate"] - 0.25) <= 1e-3, body

    buckets = {item["bucket"]: item for item in body["buckets"]}
    assert buckets["30d+"]["servers"] == 1, body
    assert set(buckets) <= {"0-1d", "1-7d", "7-30d", "30d+"}, body
    assert sum(item["servers"] for item in buckets.values()) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)