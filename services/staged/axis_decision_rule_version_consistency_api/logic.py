"""Logic for the axis decision-rule version consistency service."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_decision_rule_version_consistency(db: Session) -> Dict[str, Any]:
    """Summarise axis scores and identify servers spanning rule versions."""
    scores = list(
        db.execute(
            select(McpLlmAxisScore).order_by(
                McpLlmAxisScore.server_id,
                McpLlmAxisScore.decision_rule_version,
                McpLlmAxisScore.id,
            )
        ).scalars()
    )

    versions: Dict[Any, Dict[str, Any]] = {}
    server_versions: Dict[str, set[Any]] = defaultdict(set)

    for score in scores:
        version = score.decision_rule_version
        server_id = score.server_id
        server_versions[server_id].add(version)

        if version not in versions:
            versions[version] = {
                "decision_rule_version": version,
                "rows": 0,
                "servers": set(),
                "axes": set(),
                "label_mix": defaultdict(Counter),
                "escalated": 0,
            }

        entry = versions[version]
        entry["rows"] += 1
        entry["servers"].add(server_id)
        entry["axes"].add(score.axis_name)
        entry["label_mix"][score.axis_name][score.label or "unknown"] += 1
        if score.escalated:
            entry["escalated"] += 1

    def version_sort_key(value: Any) -> tuple[int, str]:
        return (0, "") if value is None else (1, str(value))

    version_rows: List[Dict[str, Any]] = []
    for version in sorted(versions, key=version_sort_key):
        entry = versions[version]
        row_count = entry["rows"]
        version_rows.append(
            {
                "decision_rule_version": version,
                "rows": row_count,
                "servers": len(entry["servers"]),
                "axes": sorted(entry["axes"]),
                "label_mix": {
                    axis: dict(sorted(counts.items()))
                    for axis, counts in sorted(entry["label_mix"].items())
                },
                "escalation_rate": (
                    float(entry["escalated"] / row_count) if row_count else 0.0
                ),
            }
        )

    inconsistent = [
        {
            "server_id": server_id,
            "versions": sorted(server_version_set, key=version_sort_key),
        }
        for server_id, server_version_set in sorted(
            server_versions.items(), key=lambda item: str(item[0])
        )
        if len(server_version_set) > 1
    ]

    return {
        "versions": version_rows,
        "inconsistent_servers": {
            "count": len(inconsistent),
            "sample": inconsistent[:20],
        },
    }


def decision_rule_version_consistency(db: Session) -> Dict[str, Any]:
    """Alias used by the service router."""
    return get_decision_rule_version_consistency(db)


def get_axis_decision_rule_version_consistency(db: Session) -> Dict[str, Any]:
    """Alias used by API clients and contract tests."""
    return get_decision_rule_version_consistency(db)


def __main__() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="security",
                    label="pass",
                    decision_rule_version="v1",
                    escalated=False,
                    model_version="test",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-a",
                    axis_name="quality",
                    label="review",
                    decision_rule_version="v2",
                    escalated=True,
                    escalated_to="security",
                    model_version="test",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-b",
                    axis_name="security",
                    label="pass",
                    decision_rule_version="v1",
                    escalated=False,
                    model_version="test",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-b",
                    axis_name="quality",
                    label="review",
                    decision_rule_version="v2",
                    escalated=False,
                    model_version="test",
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()

        @test_app.get("/api/axis/decision-rule-consistency")
        def decision_rule_consistency_endpoint(
            db: Session = Depends(get_session),
        ) -> Dict[str, Any]:
            return get_decision_rule_version_consistency(db)

        test_app.dependency_overrides[get_session] = lambda: session
        client = TestClient(test_app)
        response = client.get("/api/axis/decision-rule-consistency")

        assert response.status_code == 200
        payload = response.json()
        assert len(payload["versions"]) == 2
        assert payload["versions"][0]["rows"] == 2
        assert payload["versions"][1]["rows"] == 2
        assert payload["inconsistent_servers"]["count"] == 2
        assert payload["inconsistent_servers"]["sample"][0]["server_id"] == "server-a"
        assert payload["versions"][1]["escalation_rate"] == 0.5

    print("PASS")


if __name__ == "__main__":
    __main__()