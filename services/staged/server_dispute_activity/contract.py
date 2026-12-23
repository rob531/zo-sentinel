"""Acceptance self-test for the server dispute activity service."""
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
    from app.models import McpScoreDispute

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    resolved_created_at = now - timedelta(days=8)
    session = testing_session()
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id="S1",
                submitted_by="reviewer-1",
                proposed_overall_risk=0.9,
                proposed_axes=["security"],
                explanation="First S1 dispute",
                reason_category="FALSE_POSITIVE",
                status="OPEN",
                admin_note=None,
                created_at=now - timedelta(days=3),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=2,
                server_id="S1",
                submitted_by="reviewer-1",
                proposed_overall_risk=0.8,
                proposed_axes=["privacy"],
                explanation="Second S1 dispute",
                reason_category="FALSE_POSITIVE",
                status="OPEN",
                admin_note=None,
                created_at=now - timedelta(days=5),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=3,
                server_id="S1",
                submitted_by="reviewer-2",
                proposed_overall_risk=0.7,
                proposed_axes=["performance"],
                explanation="Third S1 dispute",
                reason_category="UNDER_REPORTED",
                status="OPEN",
                admin_note=None,
                created_at=now - timedelta(days=10),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=4,
                server_id="S2",
                submitted_by="reviewer-2",
                proposed_overall_risk=0.6,
                proposed_axes=["security"],
                explanation="S2 dispute",
                reason_category="OTHER",
                status="OPEN",
                admin_note=None,
                created_at=now - timedelta(days=4),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=5,
                server_id="S2",
                submitted_by="reviewer-1",
                proposed_overall_risk=0.5,
                proposed_axes=["security"],
                explanation="Resolved S2 dispute",
                reason_category="OTHER",
                status="RESOLVED",
                admin_note="Confirmed after review",
                created_at=resolved_created_at,
                resolved_at=resolved_created_at + timedelta(days=4),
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(test_app)
    response = client.get("/api/disputes/server-activity?days=30&limit=20")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_open"] == 4, body
    assert body["servers"][0]["server_id"] == "S1", body
    assert body["servers"][0]["open_disputes"] == 3, body
    assert abs(body["mean_resolution_days"] - 4.0) < 1e-6, body
    assert "RESOLVED" in body["status_mix"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)