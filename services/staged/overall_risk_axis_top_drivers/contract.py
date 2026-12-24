"""Acceptance self-test for the overall risk axis top drivers service."""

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
    from app.models import McpLlmAxisScore, McpServerRegistry

    from .logic import compute_axis_drivers
    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    McpLlmAxisScore.__table__.create(engine, checkfirst=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add_all(
            [
                McpServerRegistry(server_id="srv-high-1", name="High One", risk_tier="HIGH"),
                McpServerRegistry(server_id="srv-high-2", name="High Two", risk_tier="HIGH"),
                McpServerRegistry(server_id="srv-low-1", name="Low One", risk_tier="LOW"),
            ]
        )
        session.flush()

        axes = [
            "overall_risk",
            "auth_strength",
            "capability_breadth",
            "data_sensitivity",
            "network_egress",
            "maintainer_trust",
            "exploit_surface",
        ]
        values = {
            "srv-high-1": {
                "overall_risk": ("HIGH_RISK", 0.95),
                "auth_strength": ("HIGH_RISK", 0.80),
                "capability_breadth": ("HIGH_RISK", 0.60),
                "data_sensitivity": ("HIGH_RISK", 0.70),
                "network_egress": ("HIGH_RISK", 0.90),
                "maintainer_trust": ("HIGH_RISK", 0.50),
                "exploit_surface": ("HIGH_RISK", 0.40),
            },
            "srv-high-2": {
                "overall_risk": ("CAUTION_LIMITED", 0.80),
                "auth_strength": ("HIGH_RISK", 0.70),
                "capability_breadth": ("HIGH_RISK", 0.50),
                "data_sensitivity": ("HIGH_RISK", 0.60),
                "network_egress": ("HIGH_RISK", 0.80),
                "maintainer_trust": ("HIGH_RISK", 0.50),
                "exploit_surface": ("HIGH_RISK", 0.40),
            },
            "srv-low-1": {
                "overall_risk": ("LOW_RISK", 0.10),
                "auth_strength": ("LOW_RISK", 0.30),
                "capability_breadth": ("LOW_RISK", 0.40),
                "data_sensitivity": ("LOW_RISK", 0.20),
                "network_egress": ("LOW_RISK", 0.10),
                "maintainer_trust": ("LOW_RISK", 0.40),
                "exploit_surface": ("LOW_RISK", 0.30),
            },
        }
        risk_tiers = {
            "srv-high-1": "HIGH",
            "srv-high-2": "HIGH",
            "srv-low-1": "LOW",
        }

        score_id = 1
        scored_at = datetime(2025, 1, 1, 12, 0, 0)
        pure_rows = []
        for server_id, server_values in values.items():
            for axis_name in axes:
                label, p_top = server_values[axis_name]
                session.add(
                    McpLlmAxisScore(
                        id=score_id,
                        server_id=server_id,
                        axis_name=axis_name,
                        label=label,
                        p_top=p_top,
                        p_critical=p_top / 2,
                        p_danger=p_top / 2,
                        escalated=False,
                        model_version="contract-test",
                        scored_at=scored_at,
                    )
                )
                pure_rows.append(
                    {
                        "server_id": server_id,
                        "axis_name": axis_name,
                        "label": label,
                        "p_top": p_top,
                        "risk_tier": risk_tiers[server_id],
                    }
                )
                score_id += 1
        session.commit()
    finally:
        session.close()

    computed = compute_axis_drivers(pure_rows, 6)
    assert isinstance(computed, dict), computed
    assert isinstance(computed.get("drivers"), list), computed
    assert len(computed["drivers"]) == 6, computed
    assert isinstance(computed["drivers"][0]["delta"], float), computed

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
    response = client.get("/api/scoring/axis-top-drivers?limit=6")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["limit"] == 6, body
    assert isinstance(body["drivers"], list), body
    assert len(body["drivers"]) == 6, body
    assert isinstance(body["drivers"][0]["delta"], float), body
    assert body["cohorts"]["high"] >= 1, body
    assert body["cohorts"]["low"] >= 1, body
    assert body["drivers"][0]["axis"] == "network_egress", body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)