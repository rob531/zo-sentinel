"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative application data through the real SQLAlchemy session and
returns the reason-category dispute profile used by the API router.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return None


def _resolution_days(created_at: Any, resolved_at: Any) -> Optional[float]:
    created = _as_datetime(created_at)
    resolved = _as_datetime(resolved_at)
    if created is None or resolved is None:
        return None

    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=timezone.utc)
    return max(0.0, (resolved - created).total_seconds() / 86400.0)


def get_reason_category_profile(db: Session) -> Dict[str, Any]:
    """Return dispute counts and resolution statistics by reason category."""
    rows = db.execute(
        select(
            McpScoreDispute.reason_category,
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for reason_category, status, created_at, resolved_at in rows:
        category = reason_category or "unknown"
        if category not in grouped:
            grouped[category] = {
                "reason_category": category,
                "count": 0,
                "open": 0,
                "resolved": 0,
                "_resolution_days": [],
            }

        entry = grouped[category]
        entry["count"] += 1
        normalized_status = (status or "unknown").strip().lower()
        if normalized_status == "open":
            entry["open"] += 1
        else:
            entry["resolved"] += 1
            days = _resolution_days(created_at, resolved_at)
            if days is not None:
                entry["_resolution_days"].append(days)

    categories: List[Dict[str, Any]] = []
    for entry in grouped.values():
        durations = entry.pop("_resolution_days")
        entry["avg_resolution_days"] = (
            round(sum(durations) / len(durations), 2) if durations else None
        )
        categories.append(entry)

    categories.sort(key=lambda item: item["reason_category"])
    return {
        "total": sum(category["count"] for category in categories),
        "categories": categories,
    }


def reason_category_profile(db: Session) -> Dict[str, Any]:
    """Compatibility name for the reason-category profile computation."""
    return get_reason_category_profile(db)


def _self_test() -> None:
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
    McpScoreDispute.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    that_app = FastAPI()

    @that_app.get("/api/disputes/reason-categories")
    def reason_categories(db: Session = Depends(get_session)):
        return get_reason_category_profile(db)

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    db = TestingSession()
    try:
        db.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id=1,
                    submitted_by=1,
                    reason_category="accuracy",
                    proposed_overall_risk=0.5,
                    explanation="First accuracy dispute",
                    status="open",
                    created_at=datetime(2024, 1, 1),
                ),
                McpScoreDispute(
                    id=2,
                    server_id=1,
                    submitted_by=1,
                    reason_category="accuracy",
                    proposed_overall_risk=0.6,
                    explanation="Second accuracy dispute",
                    status="accepted",
                    created_at=datetime(2024, 1, 2),
                    resolved_at=datetime(2024, 1, 3),
                ),
                McpScoreDispute(
                    id=3,
                    server_id=1,
                    submitted_by=1,
                    reason_category="availability",
                    proposed_overall_risk=0.7,
                    explanation="Availability dispute",
                    status="rejected",
                    created_at=datetime(2024, 1, 3),
                    resolved_at=datetime(2024, 1, 5),
                ),
                McpScoreDispute(
                    id=4,
                    server_id=1,
                    submitted_by=1,
                    reason_category="privacy",
                    proposed_overall_risk=0.8,
                    explanation="Privacy dispute",
                    status="open",
                    created_at=datetime(2024, 1, 4),
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = TestClient(that_app).get("/api/disputes/reason-categories")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["categories"]) == 3
    assert sum(category["count"] for category in payload["categories"]) == 4
    assert all(
        category["open"] + category["resolved"] == category["count"]
        for category in payload["categories"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()