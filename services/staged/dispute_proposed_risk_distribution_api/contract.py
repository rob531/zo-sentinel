"""Acceptance self-test for the proposed-risk distribution API."""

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpScoreDispute(
            server_id="srv-1",
            submitted_by="reviewer-1",
            proposed_overall_risk="HIGH",
            reason_category="scope",
            explanation="The proposed risk was increased.",
            status="OPEN",
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-2",
            submitted_by="reviewer-1",
            proposed_overall_risk="HIGH",
            reason_category="scope",
            explanation="The proposed risk was increased.",
            status="OPEN",
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-3",
            submitted_by="reviewer-2",
            proposed_overall_risk="LOW",
            reason_category="evidence",
            explanation="The proposed risk was reduced.",
            status="OPEN",
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv-4",
            submitted_by="reviewer-2",
            proposed_overall_risk="LOW",
            reason_category="evidence",
            explanation="The proposed risk was reduced.",
            status="RESOLVED",
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/disputes/proposed-risk-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert sum(body["by_status"].values()) == body["total"], body
    assert all(count >= 1 for count in body["by_status"].values()), body
    assert all(count >= 1 for count in body["by_proposed_risk"].values()), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)