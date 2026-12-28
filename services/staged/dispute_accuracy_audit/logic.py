"""Data and computation layer for dispute accuracy auditing."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def get_dispute_accuracy(db: Session) -> Dict[str, Any]:
    """Calculate agreement between resolved disputes and current risk tiers."""
    rows = db.execute(
        select(
            McpScoreDispute.proposed_overall_risk,
            McpServerRegistry.risk_tier,
            McpScoreDispute.server_id,
            McpScoreDispute.reason_category,
            McpScoreDispute.resolved_at,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
        .where(McpScoreDispute.status == "resolved")
        .order_by(
            McpScoreDispute.reason_category,
            McpScoreDispute.resolved_at,
            McpScoreDispute.id,
        )
    ).all()

    total_resolved = len(rows)
    agreement_count = 0
    disagreements: list[Dict[str, Any]] = []
    categories: Dict[str, Dict[str, Any]] = {}

    for proposed_risk, current_tier, server_id, reason_category, _resolved_at in rows:
        category = reason_category or "unknown"
        agrees = current_tier is not None and proposed_risk == current_tier

        if agrees:
            agreement_count += 1
        else:
            disagreements.append(
                {
                    "server_id": server_id,
                    "proposed_overall_risk": proposed_risk,
                    "current_risk_tier": current_tier,
                }
            )

        category_stats = categories.setdefault(
            category,
            {
                "count": 0,
                "agreement_count": 0,
                "disagreement_count": 0,
            },
        )
        category_stats["count"] += 1
        if agrees:
            category_stats["agreement_count"] += 1
        else:
            category_stats["disagreement_count"] += 1

    disagreement_count = total_resolved - agreement_count
    for category_stats in categories.values():
        count = category_stats["count"]
        category_stats["mean_agreement"] = (
            category_stats["agreement_count"] / count if count else 0.0
        )

    return {
        "total_resolved": total_resolved,
        "agreement_count": agreement_count,
        "disagreement_count": disagreement_count,
        "agreement_rate": agreement_count / total_resolved if total_resolved else 0.0,
        "disagreements": disagreements,
        "breakdown_by_reason_category": categories,
    }


def dispute_accuracy(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the dispute accuracy computation."""
    return get_dispute_accuracy(db)


def dispute_accuracy_audit(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the dispute accuracy computation."""
    return get_dispute_accuracy(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    that_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/accuracy")
    def accuracy_endpoint(session: Session = Depends(get_session)):
        return get_dispute_accuracy(session)

    resolved_at = datetime.now(timezone.utc)
    with TestSession() as session:
        servers = [
            McpServerRegistry(server_id="server-agree-1", name="Agree 1", risk_tier="low"),
            McpServerRegistry(server_id="server-agree-2", name="Agree 2", risk_tier="high"),
            McpServerRegistry(
                server_id="server-disagree-1",
                name="Disagree 1",
                risk_tier="medium",
            ),
            McpServerRegistry(server_id="server-disagree-2", name="Disagree 2", risk_tier=None),
        ]
        session.add_all(servers)

        disputes = [
            McpScoreDispute(
                server_id="server-agree-1",
                submitted_by="auditor@example.test",
                explanation="Agreement 1",
                proposed_overall_risk="low",
                reason_category="axis_mismatch",
                status="resolved",
                resolved_at=resolved_at,
            ),
            McpScoreDispute(
                server_id="server-agree-2",
                submitted_by="auditor@example.test",
                explanation="Agreement 2",
                proposed_overall_risk="high",
                reason_category="context_difference",
                status="resolved",
                resolved_at=resolved_at,
            ),
            McpScoreDispute(
                server_id="server-disagree-1",
                submitted_by="auditor@example.test",
                explanation="Disagreement 1",
                proposed_overall_risk="critical",
                reason_category="axis_mismatch",
                status="resolved",
                resolved_at=resolved_at,
            ),
            McpScoreDispute(
                server_id="server-disagree-2",
                submitted_by="auditor@example.test",
                explanation="Disagreement 2",
                proposed_overall_risk="low",
                reason_category="context_difference",
                status="resolved",
                resolved_at=resolved_at,
            ),
        ]
        session.add_all(disputes)
        session.commit()

    response = TestClient(that_app).get("/api/disputes/accuracy")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_resolved"] == 4
    assert payload["agreement_count"] == 2
    assert payload["disagreement_count"] == 2
    assert payload["agreement_rate"] == 0.5
    assert any(
        item["server_id"] == "server-disagree-1"
        for item in payload["disagreements"]
    )
    print("PASS")