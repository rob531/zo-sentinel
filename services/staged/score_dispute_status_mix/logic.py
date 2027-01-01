"""logic.py -- the service's data/computation layer for dispute status mixes."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def score_dispute_status_mix(db: Session) -> Dict[str, object]:
    """Return dispute counts grouped by status and the unresolved count."""
    rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
        .order_by(McpScoreDispute.status)
    ).all()

    by_status: List[Dict[str, object]] = []
    total = 0
    unresolved = 0

    for status, count in rows:
        count = int(count)
        by_status.append({"status": str(status), "count": count})
        total += count
        if status not in ("resolved", "rejected"):
            unresolved += count

    return {
        "total": total,
        "by_status": by_status,
        "unresolved": unresolved,
    }


def get_status_mix(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for the status-mix computation."""
    return score_dispute_status_mix(db)


def status_mix(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for the status-mix computation."""
    return score_dispute_status_mix(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    seeded = [
        (1, 101, "alice", 0.8, "policy", "open"),
        (2, 102, "bob", 0.6, "quality", "open"),
        (3, 103, "carol", 0.7, "policy", "open"),
        (4, 104, "dave", 0.9, "quality", "investigating"),
        (5, 105, "erin", 0.5, "policy", "resolved"),
        (6, 106, "frank", 0.4, "quality", "rejected"),
    ]
    for row_id, server_id, submitted_by, risk, category, status in seeded:
        testing_session.add(
            McpScoreDispute(
                id=row_id,
                server_id=server_id,
                submitted_by=submitted_by,
                proposed_overall_risk=risk,
                reason_category=category,
                status=status,
                explanation=f"seeded dispute {row_id}",
            )
        )
    testing_session.commit()

    local_app = FastAPI()

    @local_app.get("/api/disputes/status-mix")
    def read_status_mix(session=__import__("fastapi").Depends(get_session)):
        return score_dispute_status_mix(session)

    def override_get_session():
        yield testing_session

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/disputes/status-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 6
    assert payload["unresolved"] == 4
    assert all(bucket["count"] > 0 for bucket in payload["by_status"])
    print("PASS")