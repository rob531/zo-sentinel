from __future__ import annotations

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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now()
    session = TestingSession()
    session.add(
        McpScoreDispute(
            server_id="srv1",
            status="open",
            proposed_overall_risk="HIGH",
            reason_category="data_quality",
            explanation="Open dispute",
            submitted_by="analyst-1",
            created_at=now - timedelta(hours=2),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv2",
            status="open",
            proposed_overall_risk="LOW",
            reason_category="model_uncertainty",
            explanation="Older open dispute",
            submitted_by="analyst-1",
            created_at=now - timedelta(days=45),
        )
    )
    session.add(
        McpScoreDispute(
            server_id="srv3",
            status="resolved",
            proposed_overall_risk="MEDIUM",
            reason_category="data_quality",
            explanation="Resolved dispute",
            submitted_by="analyst-1",
            created_at=now - timedelta(days=10),
            resolved_at=now - timedelta(days=9),
        )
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
    response = client.get("/api/disputes/open-ageing")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["open_total"] == 2, body
    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets.get("24h") == 1, body
    assert buckets.get("older") == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)