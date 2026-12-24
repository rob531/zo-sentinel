from __future__ import annotations

import sys
from datetime import datetime, timedelta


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

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id="srv-open-1",
                submitted_by="analyst-1",
                proposed_overall_risk="HIGH",
                proposed_axes={"security": 80},
                reason_category="false_positive",
                explanation="Open false-positive dispute",
                status="OPEN",
                created_at=now - timedelta(hours=3),
            ),
            McpScoreDispute(
                id=2,
                server_id="srv-open-2",
                submitted_by="analyst-2",
                proposed_overall_risk="MEDIUM",
                proposed_axes={"security": 60},
                reason_category="score_mismatch",
                explanation="Open score-mismatch dispute",
                status="OPEN",
                created_at=now - timedelta(hours=5),
            ),
            McpScoreDispute(
                id=3,
                server_id="srv-open-3",
                submitted_by="analyst-3",
                proposed_overall_risk="LOW",
                proposed_axes={"security": 40},
                reason_category="false_positive",
                explanation="Open false-positive dispute",
                status="OPEN",
                created_at=now - timedelta(hours=7),
            ),
            McpScoreDispute(
                id=4,
                server_id="srv-resolved-1",
                submitted_by="analyst-1",
                proposed_overall_risk="HIGH",
                proposed_axes={"security": 75},
                reason_category="false_positive",
                explanation="Resolved false-positive dispute",
                status="RESOLVED",
                created_at=now - timedelta(hours=14),
                resolved_at=now - timedelta(hours=12),
            ),
            McpScoreDispute(
                id=5,
                server_id="srv-resolved-2",
                submitted_by="analyst-2",
                proposed_overall_risk="MEDIUM",
                proposed_axes={"security": 55},
                reason_category="false_positive",
                explanation="Resolved false-positive dispute",
                status="RESOLVED",
                created_at=now - timedelta(hours=30),
                resolved_at=now - timedelta(hours=24),
            ),
            McpScoreDispute(
                id=6,
                server_id="srv-resolved-3",
                submitted_by="analyst-3",
                proposed_overall_risk="LOW",
                proposed_axes={"security": 35},
                reason_category="score_mismatch",
                explanation="Resolved score-mismatch dispute",
                status="RESOLVED",
                created_at=now - timedelta(hours=44),
                resolved_at=now - timedelta(hours=34),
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
    response = client.get("/api/disputes/turnaround")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resolved"]["count"] == 3, body
    assert len(body["by_reason_category"]) == 2, body
    assert body["resolved"]["median_turnaround_hours"] is not None, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)