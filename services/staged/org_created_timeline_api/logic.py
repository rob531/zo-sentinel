"""logic.py -- organization creation timeline data and computation layer."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org


def org_created_timeline(db: Session, days: int = 90) -> dict:
    """Return organization creation activity for the requested calendar window."""
    if days < 0:
        raise ValueError("days must be non-negative")

    end_date = date.today()
    start_date = end_date - timedelta(days=max(days - 1, 0))

    rows = db.execute(select(Org.created_at).order_by(Org.created_at)).all()
    created_dates = [
        value.date() if isinstance(value, datetime) else value
        for (value,) in rows
        if value is not None
    ]

    new_orgs: Dict[date, int] = {}
    for created_date in created_dates:
        if start_date <= created_date <= end_date:
            new_orgs[created_date] = new_orgs.get(created_date, 0) + 1

    cumulative_by_date: Dict[date, int] = {}
    running_total = 0
    unique_created_dates = sorted(set(created_dates))
    for created_date in unique_created_dates:
        running_total += sum(
            1
            for candidate in created_dates
            if candidate == created_date
        )
        cumulative_by_date[created_date] = running_total

    series: List[dict] = []
    current_date = start_date
    while current_date <= end_date:
        series.append(
            {
                "date": current_date.isoformat(),
                "new_orgs": new_orgs.get(current_date, 0),
                "cumulative_orgs": sum(
                    1
                    for candidate in created_dates
                    if candidate <= current_date
                ),
            }
        )
        current_date += timedelta(days=1)

    return {
        "total_orgs": len(created_dates),
        "window_days": days,
        "series": series,
    }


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
    Org.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with TestingSessionLocal() as session:
        now = datetime.now()
        session.add_all(
            [
                Org(id="org-1", name="Org One", created_at=now),
                Org(id="org-2", name="Org Two", created_at=now),
                Org(
                    id="org-3",
                    name="Org Three",
                    created_at=now - timedelta(days=1),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/orgs/created-timeline")
    def read_created_timeline(db: Session = Depends(get_session)):
        return org_created_timeline(db, days=90)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/orgs/created-timeline")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_orgs"] == 3
    assert any(entry["new_orgs"] == 2 for entry in payload["series"])
    assert [entry["date"] for entry in payload["series"]] == sorted(
        entry["date"] for entry in payload["series"]
    )

    print("PASS")