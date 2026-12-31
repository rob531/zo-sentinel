"""contract.py -- acceptance self-test for the tool SHA-256 churn API."""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    today = date.today()
    earlier = today - timedelta(days=10)
    observed = datetime.now() - timedelta(days=10)

    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                tool_name="tool_a",
                tool_sha256="stable-a",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                tool_name="tool_a",
                tool_sha256="stable-a",
                read_date=today,
                observed_at=datetime.now(),
                source="contract",
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv2",
                tool_name="tool_a",
                tool_sha256="hash-one",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv2",
                tool_name="tool_a",
                tool_sha256="hash-two",
                read_date=today,
                observed_at=datetime.now(),
                source="contract",
            ),
            McpToolListSnapshot(
                id=5,
                server_id="srv3",
                tool_name="tool_a",
                tool_sha256="removed-a",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=6,
                server_id="srv1",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=7,
                server_id="srv1",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=today,
                observed_at=datetime.now(),
                source="contract",
            ),
            McpToolListSnapshot(
                id=8,
                server_id="srv2",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=9,
                server_id="srv2",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=today,
                observed_at=datetime.now(),
                source="contract",
            ),
            McpToolListSnapshot(
                id=10,
                server_id="srv3",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=earlier,
                observed_at=observed,
                source="contract",
            ),
            McpToolListSnapshot(
                id=11,
                server_id="srv3",
                tool_name="tool_b",
                tool_sha256="stable-b",
                read_date=today,
                observed_at=datetime.now(),
                source="contract",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/tools/sha-churn?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["changed_tools"] == 1, body
    assert body["removed_tools"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)