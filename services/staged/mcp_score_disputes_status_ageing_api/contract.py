"""Acceptance self-test for the staged status-ageing service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                server_id="srv1",
                submitted_by="acceptance-user",
                proposed_overall_risk=0.5,
                proposed_axes={},
                reason_category="general",
                explanation="Acceptance test dispute",
                public_reason="Acceptance test dispute",
                status="open",
                created_at=now - timedelta(days=3),
            ),
            McpScoreDispute(
                server_id="srv2",
                submitted_by="acceptance-user",
                proposed_overall_risk=0.5,
                proposed_axes={},
                reason_category="general",
                explanation="Acceptance test dispute",
                public_reason="Acceptance test dispute",
                status="resolved",
                created_at=now - timedelta(days=4),
                resolved_at=now - timedelta(days=2),
            ),
            McpScoreDispute(
                server_id="srv3",
                submitted_by="acceptance-user",
                proposed_overall_risk=0.5,
                proposed_axes={},
                reason_category="supplier",
                explanation="Acceptance test dispute",
                public_reason="Acceptance test dispute",
                status="open",
                created_at=now - timedelta(hours=1),
            ),
        ]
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
    response = client.get("/api/disputes/status-ageing")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    by_status = {entry["status"]: entry["count"] for entry in body["by_status"]}
    assert by_status.get("open") == 2, body
    assert body["resolved_median_latency_days"] == 2, body

    by_reason = {entry["reason_category"]: entry["count"] for entry in body["by_reason"]}
    assert by_reason.get("supplier") == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)