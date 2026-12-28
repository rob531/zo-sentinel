"""Data and computation layer for the perspective created-timeline API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective


def _day_expression(db: Session):
    """Return a day-truncated expression for the active database dialect."""
    if db.get_bind().dialect.name == "postgresql":
        return func.date_trunc("day", Perspective.created_at)
    return func.date(Perspective.created_at)


def _as_date_string(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def get_created_timeline(db: Session) -> Dict[str, Any]:
    """Return perspective counts by creation day and organisation."""
    total = int(
        db.execute(select(func.count()).select_from(Perspective)).scalar_one()
    )

    day_expression = _day_expression(db)
    day_rows = db.execute(
        select(
            day_expression.label("day"),
            func.count().label("count"),
        )
        .group_by(day_expression)
        .order_by(day_expression)
    ).all()

    org_rows = db.execute(
        select(
            Perspective.org_id.label("org_id"),
            func.count().label("count"),
        )
        .group_by(Perspective.org_id)
        .order_by(Perspective.org_id)
    ).all()

    return {
        "total": total,
        "by_day": [
            {"date": _as_date_string(day), "count": int(count)}
            for day, count in day_rows
        ],
        "by_org": [
            {"org_id": org_id, "count": int(count)}
            for org_id, count in org_rows
        ],
    }


created_timeline = get_created_timeline


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as session:
        session.add_all(
            [
                Perspective(
                    id="perspective-1",
                    org_id="org-1",
                    name="First",
                    created_by="user-1",
                    facet_filters={},
                    created_at=datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc),
                ),
                Perspective(
                    id="perspective-2",
                    org_id="org-1",
                    name="Second",
                    created_by="user-1",
                    facet_filters={},
                    created_at=datetime(2024, 1, 1, 18, 0, tzinfo=timezone.utc),
                ),
                Perspective(
                    id="perspective-3",
                    org_id="org-2",
                    name="Third",
                    created_by="user-2",
                    facet_filters={},
                    created_at=datetime(2024, 1, 2, 9, 0, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/profile/perspective/created-timeline")
    def created_timeline_endpoint(db: Session = Depends(get_session)):
        return get_created_timeline(db)

    response = TestClient(test_app).get(
        "/api/profile/perspective/created-timeline"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert any(item["count"] == 2 for item in payload["by_day"])
    assert len(payload["by_org"]) == 2
    print("PASS")