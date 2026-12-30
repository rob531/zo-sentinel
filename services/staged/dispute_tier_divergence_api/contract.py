from __future__ import annotations

import sys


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-agree",
                name="Agreeing server",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-diverge-1",
                name="Diverging server one",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-diverge-2",
                name="Diverging server two",
                risk_tier="LOW",
            ),
            McpScoreDispute(
                id=1,
                server_id="srv-agree",
                submitted_by="reviewer@example.com",
                proposed_overall_risk="HIGH",
                reason_category="other",
                explanation="Proposed tier agrees with the registry.",
                status="open",
            ),
            McpScoreDispute(
                id=2,
                server_id="srv-diverge-1",
                submitted_by="reviewer@example.com",
                proposed_overall_risk="LOW",
                reason_category="model_miscalibration",
                explanation="Proposed tier diverges from the registry.",
                status="open",
            ),
            McpScoreDispute(
                id=3,
                server_id="srv-diverge-2",
                submitted_by="reviewer@example.com",
                proposed_overall_risk="MEDIUM",
                reason_category="model_miscalibration",
                explanation="Proposed tier diverges from the registry.",
                status="open",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/disputes/tier-divergence?status=open")
    assert response.status_code == 200, response.text

    body = response.json()
    summary = body["summary"]
    assert summary["total"] == 3, body
    assert summary["agreeing"] == 1, body
    assert summary["diverging"] == 2, body
    assert summary["by_reason_category"]["model_miscalibration"] == 2, body
    assert len(body["disputes"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)