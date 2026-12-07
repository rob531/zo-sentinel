"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _as_datetime(value: Any) -> Optional[datetime]:
    """Convert ORM or SQLite timestamp values to a comparable datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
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


def _resolution_hours(created_at: Any, resolved_at: Any) -> Optional[float]:
    """Return elapsed resolution time in hours, excluding unresolved rows."""
    created = _as_datetime(created_at)
    resolved = _as_datetime(resolved_at)
    if created is None or resolved is None:
        return None
    elapsed = (resolved - created).total_seconds() / 3600.0
    return max(0.0, elapsed)


def get_resolution_ledger(db: Session) -> Dict[str, Any]:
    """Build the dispute resolution ledger from the authoritative dispute table."""
    disputes = list(
        db.execute(
            select(McpScoreDispute).order_by(McpScoreDispute.created_at.desc())
        ).scalars()
    )

    by_status: Dict[str, int] = {}
    by_reason_category: Dict[str, int] = {}
    resolution_hours: List[float] = []

    for dispute in disputes:
        status = dispute.status or "unknown"
        category = dispute.reason_category or "unknown"
        by_status[status] = by_status.get(status, 0) + 1
        by_reason_category[category] = by_reason_category.get(category, 0) + 1

        if status.lower() == "resolved":
            hours = _resolution_hours(dispute.created_at, dispute.resolved_at)
            if hours is not None:
                resolution_hours.append(hours)

    total = len(disputes)
    resolved_count = by_status.get("resolved", 0)
    open_count = total - resolved_count
    median_resolution_hours = (
        float(median(resolution_hours)) if resolution_hours else 0.0
    )

    recent = [
        {
            "id": dispute.id,
            "server_id": dispute.server_id,
            "reason_category": dispute.reason_category,
            "status": dispute.status,
            "created_at": dispute.created_at,
            "resolved_at": dispute.resolved_at,
        }
        for dispute in disputes[:50]
    ]

    return {
        "total": total,
        "open_count": open_count,
        "resolved_count": resolved_count,
        "by_status": by_status,
        "by_reason_category": by_reason_category,
        "median_resolution_hours": median_resolution_hours,
        "recent": recent,
    }


# Keep the common service-layer naming available to routers and contracts.
build_resolution_ledger = get_resolution_ledger
get_dispute_resolution_ledger = get_resolution_ledger


if __name__ == "__main__":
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    local_session = SessionLocal()

    base_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    seed_rows = [
        ("open", "configuration"),
        ("open", "configuration"),
        ("under_review", "configuration"),
        ("resolved", "authentication"),
        ("resolved", "authentication"),
    ]
    for index, (status, category) in enumerate(seed_rows):
        created = base_time.replace(hour=index)
        local_session.add(
            McpScoreDispute(
                server_id=index + 1,
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                explanation="self-test dispute",
                reason_category=category,
                status=status,
                admin_note=None,
                created_at=created,
                resolved_at=created.replace(hour=index + 2)
                if status == "resolved"
                else None,
            )
        )
    local_session.commit()

    local_app = FastAPI()

    @local_app.get("/api/disputes/resolution-ledger")
    def local_resolution_ledger(db: Session = Depends(get_session)):
        return get_resolution_ledger(db)

    def override_session():
        with SessionLocal() as db:
            yield db

    local_app.dependency_overrides[get_session] = override_session
    response = TestClient(local_app).get("/api/disputes/resolution-ledger")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    assert payload["open_count"] + payload["resolved_count"] == payload["total"]
    assert sum(payload["by_reason_category"].values()) == payload["total"]
    print("PASS")