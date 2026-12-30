"""Tier-agreement comparison over the real application database models."""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def compute_tier_agreement(
    db: Session, status: Optional[str] = None
) -> Dict[str, Any]:
    """Compare proposed dispute tiers with current registry tiers."""
    query = select(
        McpScoreDispute.id,
        McpScoreDispute.server_id,
        McpScoreDispute.proposed_overall_risk,
        McpServerRegistry.risk_tier,
        McpScoreDispute.status,
        McpScoreDispute.created_at,
    ).outerjoin(
        McpServerRegistry,
        McpServerRegistry.server_id == McpScoreDispute.server_id,
    )

    if status is not None:
        query = query.where(McpScoreDispute.status == status)

    rows = db.execute(query.order_by(McpScoreDispute.id)).all()

    disputes = []
    by_status: Dict[str, int] = {}
    agree_count = 0
    disagree_count = 0

    for row in rows:
        current_risk_tier = row.risk_tier
        agrees = (
            current_risk_tier is not None
            and row.proposed_overall_risk == current_risk_tier
        )

        if agrees:
            agree_count += 1
        else:
            disagree_count += 1

        row_status = row.status
        by_status[row_status] = by_status.get(row_status, 0) + 1

        disputes.append(
            {
                "id": row.id,
                "server_id": row.server_id,
                "proposed_overall_risk": row.proposed_overall_risk,
                "current_risk_tier": current_risk_tier,
                "agrees": agrees,
                "status": row_status,
                "created_at": row.created_at,
            }
        )

    return {
        "disputes": disputes,
        "agree_count": agree_count,
        "disagree_count": disagree_count,
        "by_status": by_status,
    }


get_tier_agreement = compute_tier_agreement
get_tier_agreement_data = compute_tier_agreement
tier_agreement_summary = compute_tier_agreement
build_tier_agreement = compute_tier_agreement
build_tier_agreement_report = compute_tier_agreement
compare_tiers = compute_tier_agreement


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    McpScoreDispute.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="server-a", risk_tier="high"),
                McpServerRegistry(server_id="server-b", risk_tier="low"),
                McpServerRegistry(server_id="server-c", risk_tier="high"),
            ]
        )
        db.add_all(
            [
                McpScoreDispute(
                    server_id="server-a",
                    submitted_by="analyst-a",
                    proposed_overall_risk="high",
                    reason_category="coverage",
                    explanation="Tier matches the registry.",
                    status="open",
                ),
                McpScoreDispute(
                    server_id="server-b",
                    submitted_by="analyst-b",
                    proposed_overall_risk="low",
                    reason_category="coverage",
                    explanation="Tier matches the registry.",
                    status="open",
                ),
                McpScoreDispute(
                    server_id="server-c",
                    submitted_by="analyst-c",
                    proposed_overall_risk="low",
                    reason_category="coverage",
                    explanation="Tier differs from the registry.",
                    status="open",
                ),
                McpScoreDispute(
                    server_id="unknown-server",
                    submitted_by="analyst-d",
                    proposed_overall_risk="medium",
                    reason_category="coverage",
                    explanation="The server is not in the registry.",
                    status="open",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/tier-agreement")
    def tier_agreement_endpoint(
        status: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return compute_tier_agreement(db, status)

    with TestClient(that_app) as client:
        response = client.get(
            "/api/disputes/tier-agreement", params={"status": "open"}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["agree_count"] == 2
        assert payload["disagree_count"] == 2
        unknown = next(
            dispute
            for dispute in payload["disputes"]
            if dispute["server_id"] == "unknown-server"
        )
        assert unknown["current_risk_tier"] is None
        assert unknown["agrees"] is False

    print("PASS")