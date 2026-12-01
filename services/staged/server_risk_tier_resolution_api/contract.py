from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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

    now = datetime.now(timezone.utc)
    axes = [
        "overall_risk",
        "auth_strength",
        "data_sensitivity",
        "code_quality",
        "operational_stability",
        "ecosystem_trust",
    ]

    session = testing_session()
    try:
        session.add(
            McpServerRegistry(
                server_id="srv-complete",
                name="Complete Server",
                registry_source="acceptance",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="srv-critical",
                name="Critical Server",
                registry_source="acceptance",
            )
        )

        score_id = 1
        for axis_name in axes:
            session.add(
                McpLlmAxisScore(
                    id=score_id,
                    server_id="srv-complete",
                    axis_name=axis_name,
                    label="GOOD",
                    label_index=0,
                    probs={"GOOD": 0.8, "CAUTION": 0.15, "CRITICAL": 0.05},
                    p_top=0.8,
                    p_critical=0.05,
                    p_danger=0.15,
                    escalated=False,
                    escalated_to=None,
                    decision_rule_version="rule-1",
                    model_version="model-1",
                    scored_at=now,
                )
            )
            score_id += 1

        for axis_name in [
            "overall_risk",
            "auth_strength",
            "code_quality",
            "operational_stability",
            "ecosystem_trust",
        ]:
            is_critical = axis_name == "auth_strength"
            session.add(
                McpLlmAxisScore(
                    id=score_id,
                    server_id="srv-critical",
                    axis_name=axis_name,
                    label="CRITICAL" if is_critical else "GOOD",
                    label_index=2 if is_critical else 0,
                    probs={
                        "GOOD": 0.05 if is_critical else 0.8,
                        "CAUTION": 0.1 if is_critical else 0.15,
                        "CRITICAL": 0.85 if is_critical else 0.05,
                    },
                    p_top=0.05 if is_critical else 0.8,
                    p_critical=0.85 if is_critical else 0.05,
                    p_danger=0.1 if is_critical else 0.15,
                    escalated=False,
                    escalated_to=None,
                    decision_rule_version="rule-1",
                    model_version="model-1",
                    scored_at=now + timedelta(seconds=1),
                )
            )
            score_id += 1

        session.commit()
    finally:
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

    complete_response = client.get("/api/servers/srv-complete/risk-tier")
    assert complete_response.status_code == 200, complete_response.text
    complete_body = complete_response.json()
    assert complete_body["server_id"] == "srv-complete", complete_body
    assert complete_body["name"] == "Complete Server", complete_body
    assert complete_body["risk_tier"] != "INSUFFICIENT", complete_body
    assert len(complete_body["axes"]) == 6, complete_body
    assert complete_body["missing_axes"] == [], complete_body
    assert complete_body["decision_rule_version"] == "rule-1", complete_body
    assert complete_body["model_version"] == "model-1", complete_body
    assert complete_body["scored_at"], complete_body

    critical_response = client.get("/api/servers/srv-critical/risk-tier")
    assert critical_response.status_code == 200, critical_response.text
    critical_body = critical_response.json()
    assert critical_body["server_id"] == "srv-critical", critical_body
    assert critical_body["name"] == "Critical Server", critical_body
    assert critical_body["risk_tier"] == "HIGH_RISK_ISOLATED", critical_body
    assert len(critical_body["missing_axes"]) == 1, critical_body
    assert "data_sensitivity" in critical_body["missing_axes"], critical_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)