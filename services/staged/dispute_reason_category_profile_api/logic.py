"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative application models through app.db's SQLAlchemy session.
The optional self-test uses a local dependency override only; the service itself
never creates an alternative data layer.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_RESOLVED_STATUSES = {"resolved", "closed", "rejected"}


def build_reason_category_profile(db: Session) -> Dict[str, object]:
    """Build the dispute distribution used by the profiling endpoint."""
    rows = db.execute(
        select(
            McpScoreDispute.reason_category,
            McpScoreDispute.status,
        )
    ).all()

    categories: Dict[str, Dict[str, object]] = {}
    open_backlog = 0
    total = 0

    for reason_category, status in rows:
        category_name = reason_category or "unknown"
        status_name = status or "unknown"
        normalized_status = status_name.lower()

        category = categories.setdefault(
            category_name,
            {
                "reason_category": category_name,
                "total": 0,
                "open": 0,
                "resolved": 0,
                "by_status": {},
            },
        )
        by_status = category["by_status"]
        by_status[status_name] = int(by_status.get(status_name, 0)) + 1
        category["total"] = int(category["total"]) + 1
        total += 1

        if normalized_status == "resolved":
            category["resolved"] = int(category["resolved"]) + 1
        elif normalized_status not in _RESOLVED_STATUSES:
            category["open"] = int(category["open"]) + 1
            open_backlog += 1

    by_category: List[Dict[str, object]] = [
        categories[name] for name in sorted(categories)
    ]

    return {
        "total": total,
        "by_category": by_category,
        "open_backlog": open_backlog,
    }


# Kept as named entry points for thin routers and direct contract callers.
reason_category_profile = build_reason_category_profile
get_reason_category_profile = build_reason_category_profile
dispute_reason_category_profile = build_reason_category_profile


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
    McpScoreDispute.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    seed_rows = [
        ("access", "open"),
        ("access", "resolved"),
        ("availability", "open"),
        ("availability", "open"),
        ("integrity", "resolved"),
        ("integrity", "open"),
    ]
    with TestSession() as db:
        for index, (category, status) in enumerate(seed_rows, start=1):
            db.add(
                McpScoreDispute(
                    id=index,
                    server_id=1,
                    reason_category=category,
                    status=status,
                    explanation="seeded dispute",
                    proposed_overall_risk=0.5,
                    submitted_by="self-test",
                )
            )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/disputes/reason-category-profile")
    def reason_category_profile_endpoint(db: Session = Depends(get_session)):
        return build_reason_category_profile(db)

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/disputes/reason-category-profile"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 6
    assert payload["open_backlog"] == 4
    assert any(
        item["reason_category"] == "access" and item["total"] == 2
        for item in payload["by_category"]
    )
    print("PASS")