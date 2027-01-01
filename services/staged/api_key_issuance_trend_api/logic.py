"""Data and computation layer for API key issuance trends."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey


def get_issuance_trend(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return daily API key issuance counts for the requested period."""
    days = max(1, min(int(days), 365))
    today = date.today()
    start_date = today - timedelta(days=days - 1)
    start = datetime.combine(start_date, time.min)
    end = datetime.combine(today + timedelta(days=1), time.min)

    day_expression = func.date(ApiKey.created_at)
    rows = db.execute(
        select(
            day_expression.label("issued_date"),
            func.count(ApiKey.id).label("key_count"),
            func.count(ApiKey.org_id.distinct()).label("distinct_orgs"),
        )
        .where(ApiKey.created_at >= start, ApiKey.created_at < end)
        .group_by(day_expression)
        .order_by(day_expression)
    ).all()

    by_date: Dict[str, Dict[str, int]] = {}
    for issued_date, key_count, distinct_orgs in rows:
        if isinstance(issued_date, datetime):
            date_value = issued_date.date().isoformat()
        elif isinstance(issued_date, date):
            date_value = issued_date.isoformat()
        else:
            date_value = str(issued_date)
        by_date[date_value] = {
            "key_count": int(key_count),
            "distinct_orgs": int(distinct_orgs),
        }

    series = []
    cumulative = 0
    for offset in range(days):
        day = start_date + timedelta(days=offset)
        date_value = day.isoformat()
        counts = by_date.get(date_value, {"key_count": 0, "distinct_orgs": 0})
        cumulative += counts["key_count"]
        series.append(
            {
                "date": date_value,
                "key_count": counts["key_count"],
                "cumulative": cumulative,
                "distinct_orgs": counts["distinct_orgs"],
            }
        )

    total_keys = int(
        db.execute(select(func.count(ApiKey.id))).scalar() or 0
    )
    distinct_orgs = int(
        db.execute(select(func.count(ApiKey.org_id.distinct()))).scalar() or 0
    )

    return {
        "days": days,
        "series": series,
        "total_keys": total_keys,
        "distinct_orgs": distinct_orgs,
    }


def issuance_trend(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for :func:`get_issuance_trend`."""
    return get_issuance_trend(db, days)


def get_issuance_trend_data(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for :func:`get_issuance_trend`."""
    return get_issuance_trend(db, days)


def __main__() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    ApiKey.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add(Org(id=1, name="Test organization"))
        session.add_all(
            [
                ApiKey(
                    id=1,
                    org_id=1,
                    key_hash="test-hash-1",
                    label="one",
                    created_at=datetime.combine(date.today() - timedelta(days=1), time(12)),
                ),
                ApiKey(
                    id=2,
                    org_id=1,
                    key_hash="test-hash-2",
                    label="two",
                    created_at=datetime.combine(date.today(), time(9)),
                ),
                ApiKey(
                    id=3,
                    org_id=2,
                    key_hash="test-hash-3",
                    label="three",
                    created_at=datetime.combine(date.today(), time(10)),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/api-keys/issuance-trend")
    def issuance_trend_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return get_issuance_trend(db, days)

    test_app.dependency_overrides[get_session] = override_get_session
    with TestClient(test_app) as client:
        response = client.get("/api/api-keys/issuance-trend?days=30")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["series"]) == payload["days"]
        assert sum(point["key_count"] for point in payload["series"]) == 3
        assert any(point["key_count"] == 1 for point in payload["series"])

    print("PASS")


if __name__ == "__main__":
    __main__()