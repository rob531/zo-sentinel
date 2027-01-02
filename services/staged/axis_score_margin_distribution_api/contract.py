"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.axis_score_margin_distribution_api.contract
"""
from __future__ import annotations

import math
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv-three-label",
                axis_name="acceptance_axis",
                decision_rule_version="v1",
                label="safe",
                label_index=0,
                model_version="acceptance-model",
                p_top=0.50,
                p_critical=0.20,
                p_danger=0.30,
                probs={"safe": 0.50, "danger": 0.30, "critical": 0.20},
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv-single-label",
                axis_name="acceptance_axis",
                decision_rule_version="v1",
                label="safe",
                label_index=0,
                model_version="acceptance-model",
                p_top=1.00,
                p_critical=0.00,
                p_danger=0.00,
                probs={"safe": 1.00},
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv-wide-margin",
                axis_name="acceptance_axis",
                decision_rule_version="v1",
                label="critical",
                label_index=0,
                model_version="acceptance-model",
                p_top=0.80,
                p_critical=0.80,
                p_danger=0.20,
                probs={"critical": 0.80, "danger": 0.20},
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv-narrow-margin",
                axis_name="acceptance_axis",
                decision_rule_version="v1",
                label="critical",
                label_index=0,
                model_version="acceptance-model",
                p_top=0.55,
                p_critical=0.55,
                p_danger=0.45,
                probs={"critical": 0.55, "danger": 0.45},
            ),
        ]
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
    response = client.get(
        "/api/axis-scores/margin-distribution",
        params={"axis_name": "acceptance_axis", "limit": 100},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["axis_name"] == "acceptance_axis", body
    assert body["total_rows"] == 4, body
    assert sum(int(band["count"]) for band in body["bands"]) == body["total_rows"], body

    band_counts = {band["band"]: int(band["count"]) for band in body["bands"]}
    assert band_counts.get("unrankable") == 1, body

    expected_mean = (0.20 + 0.60 + 0.10) / 3
    assert math.isclose(
        float(body["mean_margin"]),
        expected_mean,
        rel_tol=0.0,
        abs_tol=0.001,
    ), body

    sampled_servers = {row["server_id"] for row in body["sample"]}
    assert "srv-single-label" in sampled_servers, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loud, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)