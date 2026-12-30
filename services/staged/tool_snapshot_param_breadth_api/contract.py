"""Acceptance self-test for the tool snapshot parameter breadth API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="tool_a",
                title="Tool A",
                description="First tool",
                param_names=["alpha", "beta", "gamma"],
                annotations={"audience": ["user"]},
                tool_sha256="sha-a",
                source="acceptance",
                read_date=now,
                observed_at=now,
            ),
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="tool_b",
                title="Tool B",
                description="Second tool",
                param_names=["one", "two", "three"],
                tool_sha256="sha-b",
                source="acceptance",
                read_date=now,
                observed_at=now,
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="tool_c",
                title="Tool C",
                description="Third tool",
                param_names=["only"],
                tool_sha256="sha-c",
                source="acceptance",
                read_date=now,
                observed_at=now,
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
    response = client.get("/api/tool-snapshots/param-breadth")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["server_count"] == 2, body
    assert body["servers"][0]["server_id"] == "srv1", body
    assert body["servers"][0]["tools"] == 2, body
    assert body["servers"][0]["max_params"] == 3, body
    assert body["servers"][0]["mean_params"] == 3.0, body
    assert body["servers"][1]["server_id"] == "srv2", body
    assert body["servers"][1]["tools"] == 1, body
    assert body["servers"][1]["max_params"] == 1, body
    assert body["servers"][1]["mean_params"] == 1.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)