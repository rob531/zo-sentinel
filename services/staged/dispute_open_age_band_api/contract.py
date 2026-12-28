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

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id="srv1",
                status="open",
                reason_category="scoring",
                created_at=now - timedelta(days=1),
                proposed_overall_risk=0.75,
                explanation="One-day-old open dispute",
                submitted_by="user1",
            ),
            McpScoreDispute(
                id=2,
                server_id="srv1",
                status="open",
                reason_category="scoring",
                created_at=now - timedelta(days=10),
                proposed_overall_risk=0.5,
                explanation="Ten-day-old open dispute",
                submitted_by="user1",
            ),
            McpScoreDispute(
                id=3,
                server_id="srv1",
                status="open",
                reason_category="scoring",
                created_at=now - timedelta(days=60),
                proposed_overall_risk=0.25,
                explanation="Sixty-day-old open dispute",
                submitted_by="user1",
            ),
            McpScoreDispute(
                id=4,
                server_id="srv1",
                status="resolved",
                reason_category="scoring",
                created_at=now - timedelta(days=60),
                resolved_at=now - timedelta(days=30),
                proposed_overall_risk=0.25,
                explanation="Resolved dispute",
                submitted_by="user1",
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

    client = TestClient(app)
    response = client.get("/api/disputes/open-age-band")
    assert response.status_code == 200, response.text
    body = response.json()

    bands = {item["band"]: item["count"] for item in body["bands"]}
    assert bands["under_24h"] == 0, body
    assert bands["1d_7d"] == 1, body
    assert bands["7d_30d"] == 1, body
    assert bands["over_30d"] == 1, body
    assert body["total_open"] == 3, body
    assert {item["status"] for item in body["by_status"]} == {"open"}, body
    assert all(item["count"] == 3 for item in body["by_reason_category"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)