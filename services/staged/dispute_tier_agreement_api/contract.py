"""Acceptance self-test for the dispute tier agreement service."""
from __future__ import annotations

import sys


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(server_id="srv-agree-1", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv-agree-2", risk_tier="MEDIUM"),
            McpServerRegistry(server_id="srv-disagree", risk_tier="LOW"),
        ]
    )
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id="srv-agree-1",
                submitted_by="analyst-1",
                proposed_overall_risk="HIGH",
                reason_category="test",
                explanation="First agreeing dispute",
                status="open",
            ),
            McpScoreDispute(
                id=2,
                server_id="srv-agree-2",
                submitted_by="analyst-2",
                proposed_overall_risk="MEDIUM",
                reason_category="test",
                explanation="Second agreeing dispute",
                status="open",
            ),
            McpScoreDispute(
                id=3,
                server_id="srv-disagree",
                submitted_by="analyst-3",
                proposed_overall_risk="HIGH",
                reason_category="test",
                explanation="Disagreeing dispute",
                status="open",
            ),
            McpScoreDispute(
                id=4,
                server_id="srv-unknown",
                submitted_by="analyst-4",
                proposed_overall_risk="HIGH",
                reason_category="test",
                explanation="Dispute for an unknown server",
                status="open",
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

    with TestClient(app) as client:
        response = client.get("/api/disputes/tier-agreement?status=open")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["agree_count"] == 2, body
        assert body["disagree_count"] == 2, body
        assert len(body["disputes"]) == 4, body
        assert body["by_status"].get("open") == 4, body

        unknown = next(dispute for dispute in body["disputes"] if dispute["id"] == 4)
        assert unknown["current_risk_tier"] is None, unknown
        assert unknown["agrees"] is False, unknown

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)