"""Acceptance self-test for the score-disputes reason-category mix service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                server_id="srv-1",
                submitted_by="user-1",
                proposed_overall_risk="HIGH",
                reason_category="accuracy",
                explanation="Inaccurate assessment",
                status="open",
                created_at=now - timedelta(days=5),
            ),
            McpScoreDispute(
                server_id="srv-2",
                submitted_by="user-1",
                proposed_overall_risk="MEDIUM",
                reason_category="accuracy",
                explanation="Assessment correction",
                status="resolved",
                created_at=now - timedelta(days=15),
            ),
            McpScoreDispute(
                server_id="srv-3",
                submitted_by="user-2",
                proposed_overall_risk="LOW",
                reason_category="taxonomy",
                explanation="Incorrect category",
                status="open",
                created_at=now - timedelta(days=11),
            ),
            McpScoreDispute(
                server_id="srv-4",
                submitted_by="user-2",
                proposed_overall_risk="HIGH",
                reason_category="taxonomy",
                explanation="Category corrected",
                status="resolved",
                created_at=now - timedelta(days=20),
            ),
            McpScoreDispute(
                server_id="srv-5",
                submitted_by="user-3",
                proposed_overall_risk="MEDIUM",
                reason_category="context",
                explanation="Missing context",
                status="resolved",
                created_at=now - timedelta(days=25),
            ),
            McpScoreDispute(
                server_id="srv-6",
                submitted_by="user-3",
                proposed_overall_risk="LOW",
                reason_category="context",
                explanation="Context corrected",
                status="resolved",
                created_at=now - timedelta(days=30),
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

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/disputes/reason-category-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 6, body
    categories = body["by_reason_category"]
    assert len(categories) == 3, body
    assert sum(item["count"] for item in categories) == 6, body
    assert body["open_count"] == 2, body
    assert isinstance(body["median_open_age_days"], float), body
    assert body["median_open_age_days"] >= 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)