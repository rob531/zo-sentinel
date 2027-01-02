"""Acceptance self-test for the axis score decision-rule version rollup API."""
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

    session = TestingSession()
    session.add_all(
        [
            McpLlmAxisScore(
                id=101,
                server_id="srv1",
                axis_name="axis_a",
                decision_rule_version="rules-v1",
                model_version="model-v1",
            ),
            McpLlmAxisScore(
                id=102,
                server_id="srv2",
                axis_name="axis_b",
                decision_rule_version="rules-v1",
                model_version="model-v1",
            ),
            McpLlmAxisScore(
                id=103,
                server_id="srv3",
                axis_name="axis_a",
                decision_rule_version="rules-v2",
                model_version="model-v2",
            ),
            McpLlmAxisScore(
                id=104,
                server_id="srv3",
                axis_name="axis_b",
                decision_rule_version=None,
                model_version="model-v2",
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = _override

    client = TestClient(test_app)
    response = client.get("/api/axis-scores/decision-rule-versions")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"decision_rule_versions"}, body

    rows = body["decision_rule_versions"]
    assert len(rows) == 3, rows
    expected_keys = {
        "decision_rule_version",
        "row_count",
        "server_count",
        "axis_count",
        "min_scored_at",
        "max_scored_at",
    }
    assert all(set(row) == expected_keys for row in rows), rows
    assert all(isinstance(row["row_count"], int) for row in rows), rows
    assert all(isinstance(row["server_count"], int) for row in rows), rows
    assert all(isinstance(row["axis_count"], int) for row in rows), rows

    by_version = {row["decision_rule_version"]: row for row in rows}
    assert set(by_version) == {"rules-v1", "rules-v2", "unknown"}, by_version
    assert by_version["rules-v1"]["row_count"] == 2, by_version
    assert by_version["rules-v1"]["server_count"] == 2, by_version
    assert by_version["rules-v1"]["axis_count"] == 2, by_version
    assert by_version["rules-v2"]["row_count"] == 1, by_version
    assert by_version["unknown"]["row_count"] == 1, by_version

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)