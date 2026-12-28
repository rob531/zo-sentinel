"""Acceptance self-test for the score dispute resolution lag API."""
from __future__ import annotations

import math
import sys


def run() -> bool:
    from datetime import datetime, timedelta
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

    created_at = datetime(2025, 1, 1, 12, 0, 0)
    resolved_at = created_at + timedelta(days=2)

    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                server_id="srv-1",
                submitted_by="user-1",
                proposed_overall_risk=75.0,
                reason_category="incorrect_score",
                explanation="First unresolved dispute",
                status="open",
                created_at=created_at,
            ),
            McpScoreDispute(
                server_id="srv-2",
                submitted_by="user-2",
                proposed_overall_risk=40.0,
                reason_category="incorrect_score",
                explanation="Second unresolved dispute",
                status="open",
                created_at=created_at,
            ),
            McpScoreDispute(
                server_id="srv-3",
                submitted_by="user-3",
                proposed_overall_risk=60.0,
                reason_category="incorrect_score",
                explanation="Resolved dispute",
                status="resolved",
                created_at=created_at,
                resolved_at=resolved_at,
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

    response = TestClient(app).get("/api/disputes/lag")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["open_total"] == 2, body
    assert body["avg_resolution_days"] is not None, body
    assert math.isclose(body["avg_resolution_days"], 2.0, rel_tol=0.0, abs_tol=0.1), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)