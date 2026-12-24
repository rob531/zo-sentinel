"""Acceptance self-test for the axis label confidence matrix service."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="HIGH"))
    session.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="overall_risk",
            label="HIGH",
            label_index=0,
            p_top=0.2,
            p_critical=0.1,
            p_danger=0.1,
            model_version="contract-test",
        )
    )
    session.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="overall_risk",
            label="HIGH",
            label_index=0,
            p_top=0.4,
            p_critical=0.1,
            p_danger=0.1,
            model_version="contract-test",
        )
    )
    session.add(
        McpLlmAxisScore(
            id=3,
            server_id="srv3",
            axis_name="overall_risk",
            label="HIGH",
            label_index=0,
            p_top=0.6,
            p_critical=0.1,
            p_danger=0.1,
            model_version="contract-test",
        )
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

    response = TestClient(app).get("/api/axis/label-confidence-matrix")
    assert response.status_code == 200, response.text
    body = response.json()

    assert set(body) == {"generated_at", "matrix", "axes", "totals"}, body
    assert isinstance(body["generated_at"], str), body
    assert isinstance(body["matrix"], list), body
    assert isinstance(body["axes"], list), body
    assert body["axes"] == ["overall_risk"], body
    assert body["totals"]["rows"] == 3, body
    assert body["totals"]["servers"] == 3, body

    expected_keys = {
        "axis_name",
        "label",
        "label_index",
        "count",
        "p_top_mean",
        "p_top_median",
        "p_top_min",
        "p_top_max",
    }
    for entry in body["matrix"]:
        assert set(entry) == expected_keys, entry
        assert entry["count"] >= 1, entry

    matches = [
        entry
        for entry in body["matrix"]
        if entry["axis_name"] == "overall_risk" and entry["label"] == "HIGH"
    ]
    assert len(matches) == 1, body
    entry = matches[0]
    assert entry["count"] == 3, entry
    assert entry["p_top_median"] == 0.4, entry
    assert entry["p_top_min"] == 0.2, entry
    assert entry["p_top_max"] == 0.6, entry

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)