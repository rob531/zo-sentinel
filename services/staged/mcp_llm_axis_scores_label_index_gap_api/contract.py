"""Acceptance self-test for the staged label-index gap API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    expected_axes = [
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    ]

    session = TestingSession()
    try:
        for label_index, axis_name in enumerate(expected_axes):
            session.add(
                McpLlmAxisScore(
                    id=label_index + 1,
                    server_id="complete-server",
                    axis_name=axis_name,
                    label_index=label_index,
                    model_version="test-model",
                )
            )
        session.add(
            McpLlmAxisScore(
                id=len(expected_axes) + 1,
                server_id="partial-server",
                axis_name="auth_strength",
                label_index=0,
                model_version="test-model",
            )
        )
        session.commit()
    finally:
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
    response = client.get("/api/scoring/label-index-gaps")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["servers_total"] == 2, body
    assert body["servers_with_gaps"] == 1, body

    gapped = next(
        gap for gap in body["gaps"] if gap["server_id"] == "partial-server"
    )
    assert "exploit_surface" in gapped["missing_axes"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)