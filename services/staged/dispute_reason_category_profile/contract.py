from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpScoreDispute

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id="srv-contract",
                submitted_by="contract-user",
                reason_category="access-control",
                explanation="First access-control dispute",
                proposed_overall_risk=7.5,
                status="open",
                created_at=datetime(2024, 1, 1, 0, 0, 0),
            ),
            McpScoreDispute(
                id=2,
                server_id="srv-contract",
                submitted_by="contract-user",
                reason_category="access-control",
                explanation="Second access-control dispute",
                proposed_overall_risk=8.0,
                status="resolved",
                created_at=datetime(2024, 1, 2, 0, 0, 0),
                resolved_at=datetime(2024, 1, 2, 4, 0, 0),
            ),
            McpScoreDispute(
                id=3,
                server_id="srv-contract",
                submitted_by="contract-user",
                reason_category="access-control",
                explanation="Third access-control dispute",
                proposed_overall_risk=6.5,
                status="open",
                created_at=datetime(2024, 1, 3, 0, 0, 0),
            ),
            McpScoreDispute(
                id=4,
                server_id="srv-contract",
                submitted_by="contract-user",
                reason_category="availability",
                explanation="Availability dispute",
                proposed_overall_risk=5.0,
                status="open",
                created_at=datetime(2024, 1, 4, 0, 0, 0),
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
    response = client.get("/api/disputes/reason-category-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    categories = body["categories"]
    assert len(categories) == 2, body

    largest = max(categories, key=lambda category: category["count"])
    assert largest["reason_category"] == "access-control", body
    assert largest["count"] == 3, body
    assert sum(category["open_count"] for category in categories) == 3, body
    assert sum(category["resolved_count"] for category in categories) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)