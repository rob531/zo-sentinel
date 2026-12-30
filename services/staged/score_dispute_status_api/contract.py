"""Acceptance self-test for the score dispute status-mix API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpScoreDispute

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpScoreDispute(
                server_id=1,
                status="open",
                reason_category="axis_disagreement",
                explanation="Open dispute 1",
                proposed_overall_risk=0.7,
                submitted_by=1,
            ),
            McpScoreDispute(
                server_id=1,
                status="open",
                reason_category="axis_disagreement",
                explanation="Open dispute 2",
                proposed_overall_risk=0.8,
                submitted_by=1,
            ),
            McpScoreDispute(
                server_id=2,
                status="in_review",
                reason_category="score_context",
                explanation="Dispute under review",
                proposed_overall_risk=0.6,
                submitted_by=1,
            ),
            McpScoreDispute(
                server_id=2,
                status="in_review",
                reason_category="score_context",
                explanation="Second dispute under review",
                proposed_overall_risk=0.65,
                submitted_by=1,
            ),
            McpScoreDispute(
                server_id=3,
                status="resolved",
                reason_category="other",
                explanation="Resolved dispute",
                proposed_overall_risk=0.5,
                submitted_by=1,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/disputes/status-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 5, body

    counts = {item["status"]: item["count"] for item in body["by_status"]}
    assert counts.get("open") == 2, body
    assert counts.get("in_review") == 2, body
    assert counts.get("resolved") == 1, body
    assert body["open_total"] == 4, body

    for item in body["by_status"]:
        assert isinstance(item["status"], str), body
        assert isinstance(item["count"], int), body
        assert item["oldest_created_at"] is None or isinstance(
            item["oldest_created_at"], str
        ), body
        assert item["newest_created_at"] is None or isinstance(
            item["newest_created_at"], str
        ), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)