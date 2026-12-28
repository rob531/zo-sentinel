"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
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
    session.add_all(
        [
            McpScoreDispute(
                server_id="srv1",
                status="RESOLVED",
                admin_note="Reviewed and confirmed.",
                explanation="Confirmed the reported risk.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-1",
            ),
            McpScoreDispute(
                server_id="srv2",
                status="RESOLVED",
                admin_note=None,
                explanation="No analyst note was recorded.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-2",
            ),
            McpScoreDispute(
                server_id="srv3",
                status="OPEN",
                admin_note="Still under review.",
                explanation="Awaiting additional evidence.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-3",
            ),
            McpScoreDispute(
                server_id="srv4",
                status="OPEN",
                admin_note=None,
                explanation="Awaiting analyst review.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-4",
            ),
            McpScoreDispute(
                server_id="srv5",
                status="REJECTED",
                admin_note="   ",
                explanation="The report was rejected.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-5",
            ),
            McpScoreDispute(
                server_id="srv6",
                status="REJECTED",
                admin_note="Duplicate report.",
                explanation="The report was rejected as a duplicate.",
                proposed_overall_risk=0.5,
                reason_category="OTHER",
                submitted_by="analyst-6",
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
    response = client.get("/api/disputes/admin-note-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["statuses"]) == 3, body

    statuses = {entry["status"]: entry for entry in body["statuses"]}
    assert statuses["RESOLVED"]["total"] == 2, body
    assert statuses["RESOLVED"]["with_note"] == 1, body
    assert statuses["RESOLVED"]["with_note_rate"] == 0.5, body
    assert statuses["OPEN"]["total"] == 2, body
    assert statuses["REJECTED"]["total"] == 2, body
    assert body["unresolved_without_note"] == 2, body
    assert set(body["note_length"]) == {"min", "max", "avg", "median"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)