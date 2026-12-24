"""Acceptance self-test for the axis-score per-server completeness service."""
from __future__ import annotations

import sys


def run() -> bool:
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

    canonical_axes = (
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    )

    session = testing_session()
    session.add(McpServerRegistry(server_id="srv-complete", name="Complete", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv-partial", name="Partial", risk_tier="MEDIUM"))
    session.add(McpServerRegistry(server_id="srv-empty", name="Empty", risk_tier="LOW"))

    for index, axis_name in enumerate(canonical_axes):
        session.add(
            McpLlmAxisScore(
                id=f"score-complete-{index}",
                server_id="srv-complete",
                axis_name=axis_name,
                model_version="contract-test",
            )
        )

    for index, axis_name in enumerate(canonical_axes[:3]):
        session.add(
            McpLlmAxisScore(
                id=f"score-partial-{index}",
                server_id="srv-partial",
                axis_name=axis_name,
                model_version="contract-test",
            )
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

    with TestClient(app) as client:
        response = client.get("/api/reports/axis-score/server-completeness")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_servers"] == 3, body
    assert body["complete"] == 1, body
    assert body["partial"] == 1, body
    assert body["empty"] == 1, body
    assert body["missing_axis_counts"].get("exploit_surface", 0) > 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)