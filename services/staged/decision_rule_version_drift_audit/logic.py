"""logic.py -- read-only audit of scoring rule and model version drift."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _validated_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError) as exc:
        raise ValueError("days must be an integer") from exc
    if value < 1 or value > 365:
        raise ValueError("days must be between 1 and 365")
    return value


def audit_rule_version_drift(db: Session, days: int = 90) -> Dict[str, Any]:
    """Return rule/model version drift statistics for recent axis scores."""
    window_days = _validated_days(days)
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=window_days
    )

    records = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.scored_at,
        ).where(McpLlmAxisScore.scored_at >= cutoff)
    ).all()

    rule_counts: Counter[str] = Counter()
    model_counts: Counter[str] = Counter()
    rule_rows: Dict[str, List[Any]] = defaultdict(list)
    model_rows: Dict[str, List[Any]] = defaultdict(list)
    rule_servers: Dict[str, set[str]] = defaultdict(set)
    model_servers: Dict[str, set[str]] = defaultdict(set)

    for server_id, rule_version, model_version, scored_at in records:
        rule_key = rule_version or "unknown"
        model_key = model_version or "unknown"

        rule_counts[rule_key] += 1
        model_counts[model_key] += 1
        rule_rows[rule_key].append(scored_at)
        model_rows[model_key].append(scored_at)

        if server_id is not None:
            rule_servers[rule_key].add(str(server_id))
            model_servers[model_key].add(str(server_id))

    if rule_counts:
        highest_count = max(rule_counts.values())
        current_rule_version = sorted(
            version
            for version, count in rule_counts.items()
            if count == highest_count
        )[0]
    else:
        current_rule_version = None

    by_rule_version: List[Dict[str, Any]] = []
    for version in sorted(rule_counts):
        timestamps = [value for value in rule_rows[version] if value is not None]
        by_rule_version.append(
            {
                "decision_rule_version": version,
                "rows": rule_counts[version],
                "servers": len(rule_servers[version]),
                "latest_scored_at": max(timestamps) if timestamps else None,
                "oldest_scored_at": min(timestamps) if timestamps else None,
            }
        )

    by_model_version: List[Dict[str, Any]] = []
    for version in sorted(model_counts):
        by_model_version.append(
            {
                "model_version": version,
                "rows": model_counts[version],
                "servers": len(model_servers[version]),
            }
        )

    stale_score_count = sum(
        count
        for version, count in rule_counts.items()
        if version != current_rule_version
    )

    return {
        "distinct_rule_versions": len(rule_counts),
        "distinct_model_versions": len(model_counts),
        "by_rule_version": by_rule_version,
        "by_model_version": by_model_version,
        "current_rule_version": current_rule_version,
        "stale_score_count": stale_score_count,
        "days": window_days,
    }


def compute_rule_version_drift(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility alias for callers using the computation naming."""
    return audit_rule_version_drift(db, days=days)


def get_rule_version_drift(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility alias for callers using the lookup naming."""
    return audit_rule_version_drift(db, days=days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_app = FastAPI()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/scores/rule-version-drift")
    def rule_version_drift(
        db: Session = Depends(get_session), days: int = 90
    ) -> Dict[str, Any]:
        return audit_rule_version_drift(db, days=days)

    with TestSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="security",
                    decision_rule_version="v3",
                    model_version="model-a",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-b",
                    axis_name="security",
                    decision_rule_version="v3",
                    model_version="model-a",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-c",
                    axis_name="security",
                    decision_rule_version="v3",
                    model_version="model-b",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-d",
                    axis_name="security",
                    decision_rule_version="v2",
                    model_version="model-a",
                ),
                McpLlmAxisScore(
                    id=5,
                    server_id="server-e",
                    axis_name="security",
                    decision_rule_version="v2",
                    model_version="model-b",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/scores/rule-version-drift")
    payload = response.json()
    assert response.status_code == 200
    assert payload["distinct_rule_versions"] == 2
    assert payload["current_rule_version"] == "v3"
    assert payload["stale_score_count"] == 2
    assert len(payload["by_rule_version"]) == 2
    print("PASS")