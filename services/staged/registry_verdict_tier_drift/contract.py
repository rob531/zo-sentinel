"""Acceptance self-test for registry_verdict_tier_drift."""

from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="verdict-missing",
                name="Verdict Missing",
                verdict=None,
                risk_tier="SAFE",
                last_assessed=now,
            ),
            McpServerRegistry(
                server_id="tier-missing",
                name="Tier Missing",
                verdict="SAFE",
                risk_tier=None,
                last_assessed=now,
            ),
            McpServerRegistry(
                server_id="tier-out-of-range",
                name="Tier Out Of Range",
                verdict="SAFE",
                risk_tier="BOGUS",
                last_assessed=now,
            ),
            McpServerRegistry(
                server_id="valid",
                name="Valid",
                verdict="SAFE",
                risk_tier="SAFE",
                last_assessed=now,
            ),
            McpServerRegistry(
                server_id="never-scored",
                name="Never Scored",
                verdict="SAFE",
                risk_tier="SAFE",
                last_assessed=now,
            ),
        ]
    )
    for score_id, server_id in enumerate(
        (
            "verdict-missing",
            "tier-missing",
            "tier-out-of-range",
            "valid",
        ),
        start=1,
    ):
        session.add(
            McpLlmAxisScore(
                id=score_id,
                server_id=server_id,
                axis_name="overall_risk",
                model_version="contract-test",
                p_top=0.1,
                label="SAFE",
                scored_at=now,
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

    with TestClient(app) as client:
        response = client.get(
            "/api/registry/verdict-tier-drift",
            params={"limit": 200},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        buckets = body["buckets"]
        assert buckets["verdict_missing"] == 1, body
        assert buckets["tier_missing"] == 1, body
        assert buckets["tier_out_of_range"] == 1, body
        assert buckets["never_scored"] == 1, body
        assert body["offenders"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)