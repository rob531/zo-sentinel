"""Acceptance self-test for the tool snapshot parameter-depth API."""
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

    session = TestingSession()
    observed_at = datetime.now(timezone.utc)
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv-depth-1",
                read_date="2025-01-01",
                tool_name="tool-zero",
                param_names=[],
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv-depth-1",
                read_date="2025-01-01",
                tool_name="tool-two",
                param_names=["alpha", "beta"],
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv-depth-2",
                read_date="2025-01-02",
                tool_name="tool-four",
                param_names=["alpha", "beta", "gamma", "delta"],
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv-depth-2",
                read_date="2025-01-02",
                tool_name="tool-twelve",
                param_names=[f"param-{index}" for index in range(12)],
                observed_at=observed_at,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    testing_app = FastAPI()
    testing_app.include_router(router)
    testing_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(testing_app)
    response = client.get("/api/tool-snapshots/param-depth")
    assert response.status_code == 200, response.text

    body = response.json()
    per_date = body["per_date"]
    assert len(per_date) == 2, body

    expected_by_date = {
        "2025-01-01": {"snapshots": 2, "tools": 2, "avg_params": 1.0},
        "2025-01-02": {"snapshots": 2, "tools": 2, "avg_params": 8.0},
    }
    for row in per_date:
        expected = expected_by_date[row["read_date"]]
        assert row["snapshots"] == expected["snapshots"], body
        assert row["tools"] == expected["tools"], body
        assert row["avg_params"] == expected["avg_params"], body
        assert sum(bucket["tools"] for bucket in row["buckets"]) == row["tools"], body

    totals = body["totals"]
    assert totals["snapshots"] == 4, body
    assert totals["tools"] == 4, body
    assert totals["avg_params"] == 4.5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)