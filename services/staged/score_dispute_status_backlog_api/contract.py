"""Acceptance self-test for the score dispute status backlog service."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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
                server_id="srv-1",
                submitted_by="user-1",
                proposed_overall_risk=0.9,
                proposed_axes=None,
                reason_category="accuracy",
                explanation="First open dispute",
                status="open",
                admin_note=None,
                public_reason=None,
                resolved_at=None,
            ),
            McpScoreDispute(
                server_id="srv-1",
                submitted_by="user-2",
                proposed_overall_risk=0.8,
                proposed_axes=None,
                reason_category="accuracy",
                explanation="Second open dispute",
                status="open",
                admin_note=None,
                public_reason=None,
                resolved_at=datetime.now(timezone.utc),
            ),
            McpScoreDispute(
                server_id="srv-2",
                submitted_by="user-1",
                proposed_overall_risk=0.7,
                proposed_axes=None,
                reason_category="coverage",
                explanation="Resolved dispute",
                status="resolved",
                admin_note=None,
                public_reason=None,
                resolved_at=None,
            ),
            McpScoreDispute(
                server_id="srv-3",
                submitted_by="user-3",
                proposed_overall_risk=0.6,
                proposed_axes=None,
                reason_category="classification",
                explanation="Dispute under review",
                status="under_review",
                admin_note=None,
                public_reason=None,
                resolved_at=None,
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/disputes/status-backlog")
    assert response.status_code == 200, response.text

    body = response.json()
    statuses = body["statuses"]
    assert len(statuses) == 3, body

    by_status = {entry["status"]: entry for entry in statuses}
    assert by_status["open"]["count"] == 2, body
    assert by_status["open"]["unresolved"] == 1, body
    assert by_status["open"]["servers"] == 1, body
    assert by_status["open"]["reason_categories"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)