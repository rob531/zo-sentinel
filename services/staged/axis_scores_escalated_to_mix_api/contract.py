"""Acceptance self-test for axis_scores_escalated_to_mix_api."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv1",
                axis_name="axis_a",
                escalated=True,
                escalated_to="reviewer",
                model_version="model-1",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv2",
                axis_name="axis_b",
                escalated=True,
                escalated_to="reviewer",
                model_version="model-1",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv3",
                axis_name="axis_c",
                escalated=True,
                escalated_to="auto_hold",
                model_version="model-1",
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv4",
                axis_name="axis_d",
                escalated=False,
                escalated_to=None,
                model_version="model-1",
            ),
        ]
    )
    s.commit()
    s.close()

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
    response = client.get("/api/axis-scores/escalated-to-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 30, body
    assert body["total_escalated"] == 3, body
    assert body["null_target_count"] == 0, body

    buckets = {item["escalated_to"]: item for item in body["escalated_to"]}
    assert set(buckets) == {"reviewer", "auto_hold"}, body
    assert buckets["reviewer"]["count"] == 2, body
    assert buckets["auto_hold"]["count"] == 1, body
    assert buckets["reviewer"]["share"] == 0.6667, body
    assert buckets["auto_hold"]["share"] == 0.3333, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)