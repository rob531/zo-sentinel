"""Logic for adapter SHA drift reporting over the real score table."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_adapter_drift_report(db: Session) -> Dict[str, Any]:
    """Build a deterministic adapter drift report from axis-score rows."""
    rows = db.execute(
        select(
            McpLlmAxisScore.adapter_sha256,
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.scored_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    distinct_adapters = set()

    for adapter_sha256, server_id, model_version, decision_rule_version, scored_at in rows:
        if adapter_sha256 is None:
            continue

        adapter_sha256 = str(adapter_sha256)
        distinct_adapters.add(adapter_sha256)
        group = grouped.setdefault(
            adapter_sha256,
            {
                "row_count": 0,
                "servers": set(),
                "model_versions": set(),
                "decision_rule_versions": set(),
                "newest_scored_at": None,
            },
        )
        group["row_count"] += 1
        if server_id is not None:
            group["servers"].add(str(server_id))
        if model_version is not None:
            group["model_versions"].add(str(model_version))
        if decision_rule_version is not None:
            group["decision_rule_versions"].add(str(decision_rule_version))
        if scored_at is not None and (
            group["newest_scored_at"] is None or scored_at > group["newest_scored_at"]
        ):
            group["newest_scored_at"] = scored_at

    adapters = []
    for adapter_sha256, group in grouped.items():
        adapters.append(
            {
                "adapter_sha256": adapter_sha256,
                "short_sha": adapter_sha256[:12],
                "row_count": group["row_count"],
                "distinct_servers": len(group["servers"]),
                "model_versions": sorted(group["model_versions"]),
                "decision_rule_versions": sorted(group["decision_rule_versions"]),
                "newest_scored_at": group["newest_scored_at"],
            }
        )

    adapters.sort(key=lambda item: (-item["row_count"], item["adapter_sha256"]))

    return {
        "total_rows": len(rows),
        "distinct_adapters": len(distinct_adapters),
        "adapters": adapters,
        "generated_at": datetime.now(timezone.utc),
    }


# Kept as small aliases for router/contract integration.
adapter_drift_report = get_adapter_drift_report
get_adapter_drift = get_adapter_drift_report
build_adapter_drift_report = get_adapter_drift_report


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine)
    McpLlmAxisScore.__table__.create(engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="security",
                    adapter_sha256="a" * 64,
                    model_version="student-v1",
                    decision_rule_version="rules-v1",
                    server_id="server-1",
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="security",
                    adapter_sha256="a" * 64,
                    model_version="student-v1",
                    decision_rule_version="rules-v1",
                    server_id="server-2",
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="security",
                    adapter_sha256="a" * 64,
                    model_version="student-v2",
                    decision_rule_version="rules-v1",
                    server_id="server-1",
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="security",
                    adapter_sha256="b" * 64,
                    model_version="student-v1",
                    decision_rule_version="rules-v1",
                    server_id="server-3",
                ),
                McpLlmAxisScore(
                    id=5,
                    axis_name="security",
                    adapter_sha256="b" * 64,
                    model_version="student-v2",
                    decision_rule_version="rules-v2",
                    server_id="server-3",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/scores/adapter-drift")
    def adapter_drift_endpoint(session: Session = Depends(get_session)):
        return get_adapter_drift_report(session)

    response = TestClient(test_app).get("/api/scores/adapter-drift")
    assert response.status_code == 200
    payload = response.json()
    assert payload["distinct_adapters"] == 2
    assert len(payload["adapters"]) == 2
    assert payload["adapters"][0]["row_count"] == 3
    print("PASS")