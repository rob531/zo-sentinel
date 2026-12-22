"""Acceptance self-test for the staged verdict reason coverage service."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-trusted-1",
                name="Trusted server 1",
                verdict="TRUSTED_GENERAL",
                verdict_reasoning="Known and documented server",
                confidence=0.8,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-trusted-2",
                name="Trusted server 2",
                verdict="TRUSTED_GENERAL",
                verdict_reasoning="",
                confidence=0.6,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-high-risk-1",
                name="High risk server",
                verdict="HIGH_RISK",
                verdict_reasoning="Untrusted execution surface",
                confidence=0.4,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-high-risk-2",
                name="Server without confidence",
                verdict="HIGH_RISK",
                verdict_reasoning="",
                confidence=None,
                risk_tier="HIGH",
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/verdict/reason-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body

    verdicts = {entry["verdict"]: entry for entry in body["verdicts"]}
    trusted = verdicts["TRUSTED_GENERAL"]
    assert trusted["server_count"] == 2, trusted
    assert trusted["with_reasoning_count"] == 1, trusted
    assert trusted["reasoning_coverage_pct"] == 50, trusted

    high_risk = verdicts["HIGH_RISK"]
    assert high_risk["server_count"] == 2, high_risk
    assert high_risk["with_reasoning_count"] == 1, high_risk
    assert high_risk["mean_confidence"] == 0.4, high_risk

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)