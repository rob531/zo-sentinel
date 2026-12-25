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
    from app.models import Base, McpScoreDispute

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    created_at = datetime(2025, 1, 1, 12, 0, 0)
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                server_id="srv-1",
                submitted_by="user-1",
                reason_category="authentication",
                explanation="Missing authentication evidence",
                proposed_overall_risk=8.5,
                status="open",
                created_at=created_at,
                resolved_at=None,
            ),
            McpScoreDispute(
                server_id="srv-1",
                submitted_by="user-1",
                reason_category="authentication",
                explanation="Insufficient authorization evidence",
                proposed_overall_risk=7.5,
                status="accepted",
                created_at=created_at,
                resolved_at=created_at + timedelta(days=2),
            ),
            McpScoreDispute(
                server_id="srv-2",
                submitted_by="user-2",
                reason_category="data_exposure",
                explanation="Potential public data exposure",
                proposed_overall_risk=9.0,
                status="rejected",
                created_at=created_at,
                resolved_at=created_at + timedelta(days=1),
            ),
            McpScoreDispute(
                server_id="srv-3",
                submitted_by="user-3",
                reason_category="tool_safety",
                explanation="Unsafe tool invocation behavior",
                proposed_overall_risk=6.0,
                status="open",
                created_at=created_at,
                resolved_at=None,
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
    response = client.get("/api/disputes/reason-categories")
    assert response.status_code == 200, response.text

    body = response.json()
    categories = body["categories"]
    assert len(categories) == 3, body
    assert sum(category["count"] for category in categories) == 4, body
    assert all(
        category["open"] + category["resolved"] == category["count"]
        for category in categories
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)