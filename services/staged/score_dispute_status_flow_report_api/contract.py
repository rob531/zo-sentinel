"""Acceptance self-test for the score dispute status flow report service."""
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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    now = datetime.utcnow()
    session = testing_session()
    session.add(
        McpServerRegistry(
            server_id="srv-1",
            name="Alpha Server",
            risk_tier="HIGH",
            verdict="BLOCK",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-2",
            name="Beta Server",
            risk_tier="LOW",
            verdict="ALLOW",
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-1",
            submitted_by="analyst-1",
            proposed_overall_risk="LOW",
            reason_category="risk_mismatch",
            explanation="The proposed risk is lower than the current tier.",
            status="OPEN",
            created_at=now - timedelta(days=10),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-2",
            submitted_by="analyst-2",
            proposed_overall_risk="HIGH",
            reason_category="false_positive",
            explanation="The proposed risk is higher than the current tier.",
            status="OPEN",
            created_at=now - timedelta(days=1),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-1",
            submitted_by="analyst-3",
            proposed_overall_risk="LOW",
            reason_category="risk_mismatch",
            explanation="A resolved dispute.",
            status="RESOLVED",
            created_at=now - timedelta(hours=48),
            resolved_at=now,
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/disputes/status-flow")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["totals"]["disputes"] == 3, body
    assert any(
        entry["status"] == "OPEN" and entry["count"] == 2
        for entry in body["by_status"]
    ), body
    assert body["resolution_hours"]["median"] == 48.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)