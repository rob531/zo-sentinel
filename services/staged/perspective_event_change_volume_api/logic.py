"""Event-volume computation over the real application data layer."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def _event_date(value: object) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()[:10]
    return str(value)[:10]


def event_volume(db: Session, days: int) -> Dict[str, object]:
    """Return daily event counts, change-type totals, and reach metrics."""
    if days < 1:
        raise ValueError("days must be at least 1")

    now = datetime.utcnow()
    cutoff = now - timedelta(days=days)
    rows = db.execute(
        select(
            func.date(PerspectiveEvent.created_at).label("event_date"),
            PerspectiveEvent.change_type,
            PerspectiveEvent.seen,
            func.count().label("event_count"),
        )
        .where(
            PerspectiveEvent.created_at >= cutoff,
            PerspectiveEvent.created_at <= now,
        )
        .group_by(
            func.date(PerspectiveEvent.created_at),
            PerspectiveEvent.change_type,
            PerspectiveEvent.seen,
        )
        .order_by(
            func.date(PerspectiveEvent.created_at),
            PerspectiveEvent.change_type,
            PerspectiveEvent.seen,
        )
    ).all()

    series: List[Dict[str, object]] = []
    totals: Dict[str, int] = {}
    unseen_total = 0

    for event_date, change_type, seen, count in rows:
        count = int(count)
        normalized_type = str(change_type)
        normalized_seen = bool(seen)
        series.append(
            {
                "date": _event_date(event_date),
                "change_type": normalized_type,
                "seen": normalized_seen,
                "count": count,
            }
        )
        totals[normalized_type] = totals.get(normalized_type, 0) + count
        if not normalized_seen:
            unseen_total += count

    perspectives_touched = int(
        db.execute(
            select(func.count(func.distinct(PerspectiveEvent.perspective_id))).where(
                PerspectiveEvent.created_at >= cutoff,
                PerspectiveEvent.created_at <= now,
            )
        ).scalar_one()
    )

    return {
        "days": days,
        "series": series,
        "totals": totals,
        "unseen_total": unseen_total,
        "perspectives_touched": perspectives_touched,
    }


get_event_volume = event_volume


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
    PerspectiveEvent.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    today = datetime.utcnow().replace(microsecond=0)
    yesterday = today - timedelta(days=1)
    with test_session_factory() as db:
        db.add_all(
            [
                PerspectiveEvent(
                    perspective_id=101,
                    server_id="server-a",
                    change_type="updated",
                    seen=False,
                    created_at=today,
                ),
                PerspectiveEvent(
                    perspective_id=102,
                    server_id="server-b",
                    change_type="updated",
                    seen=False,
                    created_at=today,
                ),
                PerspectiveEvent(
                    perspective_id=101,
                    server_id="server-a",
                    change_type="created",
                    seen=True,
                    created_at=yesterday,
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with test_session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/perspectives/event-volume")
    def event_volume_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return event_volume(db, days)

    response = TestClient(that_app).get(
        "/api/perspectives/event-volume", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["series"]) == 2
    today_date = today.date().isoformat()
    assert any(
        row["date"] == today_date and row["count"] == 2
        for row in payload["series"]
    )
    assert payload["totals"] == {"created": 1, "updated": 2}
    assert payload["unseen_total"] == 2
    assert payload["perspectives_touched"] == 2
    print("PASS")