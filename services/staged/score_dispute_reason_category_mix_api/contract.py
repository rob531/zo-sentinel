"""Contract acceptance self-test for score_dispute_reason_category_mix_api."""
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
    from app.models import Base, McpScoreDispute, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="srv-match",
            name="Matching verdict server",
            risk_tier="HIGH",
            verdict="HIGH",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-mismatch",
            name="Mismatching verdict server",
            risk_tier="LOW",
            verdict="LOW",
        )
    )

    now = datetime.utcnow()
    session.add(
        McpScoreDispute(
            server_id="srv-match",
            submitted_by="user-1",
            proposed_overall_risk="HIGH",
            explanation="First billing dispute",
            reason_category="billing",
            status="OPEN",
            created_at=now - timedelta(hours=2),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-mismatch",
            submitted_by="user-2",
            proposed_overall_risk="HIGH",
            explanation="Second billing dispute",
            reason_category="billing",
            status="RESOLVED",
            created_at=now - timedelta(hours=4),
            resolved_at=now,
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-match",
            submitted_by="user-3",
            proposed_overall_risk="MEDIUM",
            explanation="First abuse dispute",
            reason_category="abuse",
            status="OPEN",
            created_at=now - timedelta(hours=6),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-mismatch",
            submitted_by="user-4",
            proposed_overall_risk="LOW",
            explanation="Second abuse dispute",
            reason_category="abuse",
            status="RESOLVED",
            created_at=now - timedelta(hours=8),
            resolved_at=now,
        )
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
    counts = {
        (item["reason_category"], item["status"]): item["count"]
        for item in body["categories"]
    }
    assert counts == {
        ("billing", "OPEN"): 1,
        ("billing", "RESOLVED"): 1,
        ("abuse", "OPEN"): 1,
        ("abuse", "RESOLVED"): 1,
    }, body
    assert body["tier_mismatch_count"] == 2, body
    assert body["unresolved"] == 2, body
    assert isinstance(body["median_age_hours"], float), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)