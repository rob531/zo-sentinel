"""Logic for the dispute proposed-tier profile API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def get_proposed_tier_profile(
    db: Session, status: Optional[str] = None
) -> Dict[str, Any]:
    """Return dispute counts grouped by proposed overall risk tier.

    When ``status`` is supplied, only disputes with that status are included.
    Each tier reports its total count as well as its open and resolved counts.
    """
    query = select(
        McpScoreDispute.proposed_overall_risk,
        McpScoreDispute.status,
        func.count(McpScoreDispute.id),
    ).group_by(
        McpScoreDispute.proposed_overall_risk,
        McpScoreDispute.status,
    )

    if status and status.lower() != "all":
        query = query.where(McpScoreDispute.status == status)

    rows = db.execute(query).all()

    tiers: Dict[str, Dict[str, int]] = {}
    total = 0

    for tier, row_status, count in rows:
        tier_name = str(tier) if tier is not None else "unknown"
        bucket = tiers.setdefault(
            tier_name,
            {"count": 0, "open_count": 0, "resolved_count": 0},
        )
        count = int(count)
        bucket["count"] += count
        total += count

        normalized_status = (row_status or "").lower()
        if normalized_status == "open":
            bucket["open_count"] += count
        elif normalized_status == "resolved":
            bucket["resolved_count"] += count

    by_tier = [
        {
            "tier": tier,
            "count": values["count"],
            "open_count": values["open_count"],
            "resolved_count": values["resolved_count"],
        }
        for tier, values in sorted(tiers.items())
    ]

    return {
        "total": total,
        "by_proposed_tier": by_tier,
    }


# Keep the public computation entry points explicit for thin routers.
def build_proposed_tier_profile(
    db: Session, status: Optional[str] = None
) -> Dict[str, Any]:
    return get_proposed_tier_profile(db, status)


def dispute_proposed_tier_profile(
    db: Session, status: Optional[str] = None
) -> Dict[str, Any]:
    return get_proposed_tier_profile(db, status)


def proposed_tier_profile(
    db: Session, status: Optional[str] = None
) -> Dict[str, Any]:
    return get_proposed_tier_profile(db, status)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(bind=engine)

    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    db.add_all(
        [
            McpScoreDispute(
                id=1,
                explanation="seed open high",
                proposed_overall_risk="high",
                reason_category="seed",
                server_id="seed-server-1",
                status="open",
                submitted_by="seed-user-1",
            ),
            McpScoreDispute(
                id=2,
                explanation="seed resolved high",
                proposed_overall_risk="high",
                reason_category="seed",
                server_id="seed-server-2",
                status="resolved",
                submitted_by="seed-user-1",
                resolved_at=datetime.now(timezone.utc),
            ),
            McpScoreDispute(
                id=3,
                explanation="seed open low",
                proposed_overall_risk="low",
                reason_category="seed",
                server_id="seed-server-3",
                status="open",
                submitted_by="seed-user-1",
            ),
            McpScoreDispute(
                id=4,
                explanation="seed resolved low",
                proposed_overall_risk="low",
                reason_category="seed",
                server_id="seed-server-4",
                status="resolved",
                submitted_by="seed-user-1",
                resolved_at=datetime.now(timezone.utc),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/proposed-tier-profile")
    def proposed_tier_profile_endpoint(
        status: Optional[str] = None,
        session: Session = Depends(get_session),
    ):
        result = get_proposed_tier_profile(session, status)
        result["generated_at"] = datetime.now(timezone.utc).isoformat()
        return result

    response = TestClient(test_app).get(
        "/api/disputes/proposed-tier-profile"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["by_proposed_tier"] == [
        {
            "tier": "high",
            "count": 2,
            "open_count": 1,
            "resolved_count": 1,
        },
        {
            "tier": "low",
            "count": 2,
            "open_count": 1,
            "resolved_count": 1,
        },
    ]
    print("PASS")