"""logic.py -- the service's data/computation layer for reason-category distribution."""

from __future__ import annotations

from collections import Counter
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


def reason_category_distribution(db: Session) -> Dict[str, object]:
    """Return dispute counts and related aggregates grouped by reason category."""
    rows = db.execute(
        select(McpScoreDispute, McpServerRegistry)
        .outerjoin(
            McpServerRegistry,
            McpScoreDispute.server_id == McpServerRegistry.server_id,
        )
    ).all()

    categories: Dict[str, Dict[str, object]] = {}

    for dispute, registry in rows:
        category = str(dispute.reason_category)
        if category not in categories:
            categories[category] = {
                "reason_category": category,
                "dispute_count": 0,
                "distinct_servers": set(),
                "statuses": Counter(),
                "unresolved": 0,
                "tier_mismatch": 0,
            }

        entry = categories[category]
        entry["dispute_count"] = int(entry["dispute_count"]) + 1
        entry["distinct_servers"].add(dispute.server_id)

        status = dispute.status if dispute.status is not None else "other"
        entry["statuses"][status] += 1

        if dispute.resolved_at is None:
            entry["unresolved"] = int(entry["unresolved"]) + 1

        if registry is not None and dispute.proposed_overall_risk != registry.risk_tier:
            entry["tier_mismatch"] = int(entry["tier_mismatch"]) + 1

    result = []
    for entry in categories.values():
        result.append(
            {
                "reason_category": entry["reason_category"],
                "dispute_count": int(entry["dispute_count"]),
                "distinct_servers": len(entry["distinct_servers"]),
                "statuses": dict(entry["statuses"]),
                "unresolved": int(entry["unresolved"]),
                "tier_mismatch": int(entry["tier_mismatch"]),
            }
        )

    return {
        "total": len(rows),
        "categories": result,
    }


def get_reason_category_distribution(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for callers using the conventional service name."""
    return reason_category_distribution(db)


def build_reason_category_distribution(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for callers using the builder-style service name."""
    return reason_category_distribution(db)


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.metadata.create_all(
        engine,
        tables=[McpScoreDispute.__table__, McpServerRegistry.__table__],
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-a", risk_tier="high"),
                McpServerRegistry(server_id="server-b", risk_tier="low"),
            ]
        )
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id="server-a",
                    submitted_by="user-a",
                    proposed_overall_risk="medium",
                    proposed_axes={},
                    reason_category="coverage",
                    explanation="First dispute",
                    status="open",
                    resolved_at=None,
                ),
                McpScoreDispute(
                    id=2,
                    server_id="server-b",
                    submitted_by="user-b",
                    proposed_overall_risk="high",
                    proposed_axes={},
                    reason_category="coverage",
                    explanation="Second dispute",
                    status="accepted",
                    resolved_at=datetime(2024, 1, 1),
                ),
                McpScoreDispute(
                    id=3,
                    server_id="server-a",
                    submitted_by="user-a",
                    proposed_overall_risk="low",
                    proposed_axes={},
                    reason_category="classification",
                    explanation="Third dispute",
                    status="rejected",
                    resolved_at=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/reason-category-distribution")
    def reason_category_endpoint(db: Session = Depends(get_session)):
        return reason_category_distribution(db)

    response = TestClient(test_app).get(
        "/api/disputes/reason-category-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    category = next(
        item for item in payload["categories"] if item["reason_category"] == "coverage"
    )
    assert category["dispute_count"] == 2
    assert category["distinct_servers"] == 2
    assert category["unresolved"] == 1
    print("PASS")