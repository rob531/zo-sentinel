"""Logic for the score dispute status distribution service."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpScoreDispute


def get_status_distribution(db: Session) -> Dict[str, Any]:
    """Return dispute totals and counts grouped by lifecycle status."""
    rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
        .order_by(func.count().desc())
    ).all()

    by_status = [
        {"status": status if status is not None else "unknown", "count": int(count)}
        for status, count in rows
    ]

    counts = {item["status"].strip().lower(): item["count"] for item in by_status}
    return {
        "total": sum(item["count"] for item in by_status),
        "open": counts.get("open", 0),
        "resolved": counts.get("resolved", 0),
        "rejected": counts.get("rejected", 0),
        "by_status": by_status,
    }


dispute_status_distribution = get_status_distribution
get_dispute_status_distribution = get_status_distribution


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        for status, count in (("open", 2), ("resolved", 2), ("rejected", 1)):
            for _ in range(count):
                db.add(
                    McpScoreDispute(
                        server_id=1,
                        submitted_by=1,
                        reason_category="test",
                        explanation="Self-test dispute",
                        proposed_overall_risk=0.5,
                        status=status,
                    )
                )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/status/distribution")
    def status_distribution(db: Session = Depends(get_session)):
        return get_status_distribution(db)

    response = TestClient(that_app).get("/api/disputes/status/distribution")
    assert response.status_code == 200
    result = response.json()
    assert result["total"] == 5
    assert result["open"] == 2
    assert result["resolved"] == 2
    assert result["rejected"] == 1
    assert len(result["by_status"]) == 3
    assert any(item["count"] == 2 for item in result["by_status"])
    print("PASS")