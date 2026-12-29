"""logic.py -- decision-rule-version aggregation for LLM axis scores."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_decision_rule_version_mix(db: Session) -> List[Dict[str, Any]]:
    """Return axis-score row and distinct-server counts by rule version."""
    normalized_version = case(
        (
            or_(
                McpLlmAxisScore.decision_rule_version.is_(None),
                McpLlmAxisScore.decision_rule_version == "",
            ),
            "unknown",
        ),
        else_=McpLlmAxisScore.decision_rule_version,
    )

    rows = db.execute(
        select(
            normalized_version.label("decision_rule_version"),
            func.count(McpLlmAxisScore.id).label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("servers"),
            func.max(McpLlmAxisScore.scored_at).label("last_scored_at"),
        ).group_by(normalized_version)
    ).all()

    result: List[Dict[str, Any]] = []
    for version, row_count, server_count, last_scored_at in rows:
        result.append(
            {
                "decision_rule_version": str(version),
                "rows": int(row_count or 0),
                "servers": int(server_count or 0),
                "last_scored_at": _serialize_timestamp(last_scored_at),
            }
        )
    return result


def decision_rule_version_mix(db: Session) -> List[Dict[str, Any]]:
    """Compatibility alias for the decision-rule-version aggregation."""
    return get_decision_rule_version_mix(db)


def _serialize_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _build_payload(db: Session) -> Dict[str, Any]:
    versions = get_decision_rule_version_mix(db)
    return {
        "total_rows": sum(item["rows"] for item in versions),
        "versions": versions,
    }


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpLlmAxisScore.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                axis_name="critical",
                decision_rule_version="v1",
                model_version="model-a",
                server_id="server-1",
                scored_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            ),
            McpLlmAxisScore(
                id=2,
                axis_name="danger",
                decision_rule_version="v1",
                model_version="model-a",
                server_id="server-2",
                scored_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            ),
            McpLlmAxisScore(
                id=3,
                axis_name="critical",
                decision_rule_version="v2",
                model_version="model-b",
                server_id="server-3",
                scored_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
            ),
            McpLlmAxisScore(
                id=4,
                axis_name="danger",
                decision_rule_version=None,
                model_version="model-b",
                server_id="server-4",
                scored_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/scores/decision-rule-versions")
    def decision_rule_versions(session: Session = Depends(get_session)):
        return _build_payload(session)

    response = TestClient(that_app).get("/api/scores/decision-rule-versions")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["versions"]) == 3
    unknown = next(
        item for item in payload["versions"] if item["decision_rule_version"] == "unknown"
    )
    assert unknown["rows"] == 1
    print("PASS")
    db.close()
    engine.dispose()