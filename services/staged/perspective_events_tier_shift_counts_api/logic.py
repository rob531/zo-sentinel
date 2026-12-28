"""logic.py -- tier-shift counting over the real PerspectiveEvent model."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def get_tier_shift_counts(db: Session, days: int = 30) -> Dict[str, object]:
    """Count tier transitions and affected perspectives within the window."""
    if days <= 0:
        raise ValueError("days must be positive")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    window = PerspectiveEvent.created_at >= cutoff

    rows = db.execute(
        select(
            PerspectiveEvent.old_tier,
            PerspectiveEvent.new_tier,
            func.count(),
        )
        .where(window)
        .group_by(PerspectiveEvent.old_tier, PerspectiveEvent.new_tier)
    ).all()

    shifts: List[Dict[str, object]] = [
        {
            "old_tier": old_tier if old_tier is not None else "none",
            "new_tier": new_tier if new_tier is not None else "none",
            "count": int(count),
        }
        for old_tier, new_tier, count in rows
    ]
    shifts.sort(key=lambda row: (row["old_tier"], row["new_tier"]))

    total = sum(int(row["count"]) for row in shifts)
    perspectives_affected = int(
        db.execute(
            select(func.count(func.distinct(PerspectiveEvent.perspective_id)))
            .where(window)
        ).scalar_one()
    )

    return {
        "shifts": shifts,
        "total": total,
        "window_days": days,
        "perspectives_affected": perspectives_affected,
    }


def tier_shift_counts(db: Session, days: int = 30) -> Dict[str, object]:
    """Compatibility alias for the tier-shift counter."""
    return get_tier_shift_counts(db, days)


def count_tier_shifts(db: Session, days: int = 30) -> Dict[str, object]:
    """Compatibility alias for the tier-shift counter."""
    return get_tier_shift_counts(db, days)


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
    PerspectiveEvent.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    db.add_all(
        [
            PerspectiveEvent(
                change_type="tier_shift",
                perspective_id="perspective-1",
                server_id="server-1",
                old_tier="A",
                new_tier="B",
            ),
            PerspectiveEvent(
                change_type="tier_shift",
                perspective_id="perspective-1",
                server_id="server-1",
                old_tier="A",
                new_tier="B",
            ),
            PerspectiveEvent(
                change_type="tier_shift",
                perspective_id="perspective-1",
                server_id="server-2",
                old_tier="B",
                new_tier="A",
            ),
            PerspectiveEvent(
                change_type="tier_shift",
                perspective_id="perspective-2",
                server_id="server-2",
                old_tier=None,
                new_tier="C",
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()

    @test_app.get("/api/perspectives/tier-shifts")
    def tier_shifts(days: int = 30, session: Session = Depends(get_session)):
        return get_tier_shift_counts(session, days)

    test_app.dependency_overrides[get_session] = lambda: db
    response = TestClient(test_app).get(
        "/api/perspectives/tier-shifts", params={"days": 30}
    )
    payload = response.json()

    assert response.status_code == 200
    assert any(
        shift["old_tier"] == "A"
        and shift["new_tier"] == "B"
        and shift["count"] == 2
        for shift in payload["shifts"]
    )
    assert payload["total"] == 4
    assert payload["perspectives_affected"] == 2
    print("PASS")