"""Logic for the user signup cohort service.

Queries the real application ``users`` table through the application database
session and computes calendar-month signup counts.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


def _month_key(value: Any) -> str | None:
    """Return a created-at value as a UTC calendar month key."""
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        return value.strftime("%Y-%m")
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m")


def _month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def signup_cohort_series(db: Session, months: int) -> List[Dict[str, Any]]:
    """Return per-calendar-month user counts for the requested period."""
    if months < 1:
        raise ValueError("months must be at least 1")

    now = datetime.now(timezone.utc)
    current_month = _month_start(now)
    months_by_key: Dict[str, Dict[str, int]] = {}
    for offset in range(months):
        year = current_month.year
        month = current_month.month - offset
        while month < 1:
            year -= 1
            month += 12
        key = f"{year:04d}-{month:02d}"
        months_by_key[key] = {"created": 0, "local_only": 0}

    rows = db.execute(select(User.created_at, User.clerk_id)).all()
    for created_at, clerk_id in rows:
        key = _month_key(created_at)
        if key not in months_by_key:
            continue
        months_by_key[key]["created"] += 1
        if clerk_id is None:
            months_by_key[key]["local_only"] += 1

    return [
        {"month": key, **months_by_key[key]}
        for key in sorted(months_by_key)
    ]


def signup_cohort(db: Session, months: int) -> Dict[str, Any]:
    """Return the complete signup-cohort response payload."""
    series = signup_cohort_series(db, months)
    return {
        "months": months,
        "series": series,
        "total_created": sum(item["created"] for item in series),
        "total_local_only": sum(item["local_only"] for item in series),
    }


def get_signup_cohort(db: Session, months: int) -> Dict[str, Any]:
    """Compatibility entry point for the service router."""
    return signup_cohort(db, months)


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
    User.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()

    now = datetime.now(timezone.utc).replace(
        day=1, hour=12, minute=0, second=0, microsecond=0
    )
    previous = now.replace(day=1)
    previous = previous.replace(year=previous.year - 1) if previous.month == 1 else previous.replace(month=previous.month - 1)

    db.add_all(
        [
            User(
                id=1,
                email="one@example.test",
                org_id=1,
                password_hash="test",
                role="member",
                created_at=now,
                clerk_id="clerk_one",
            ),
            User(
                id=2,
                email="two@example.test",
                org_id=1,
                password_hash="test",
                role="member",
                created_at=now,
                clerk_id=None,
            ),
            User(
                id=3,
                email="three@example.test",
                org_id=1,
                password_hash="test",
                role="member",
                created_at=previous,
                clerk_id="clerk_three",
            ),
            User(
                id=4,
                email="four@example.test",
                org_id=1,
                password_hash="test",
                role="member",
                created_at=previous,
                clerk_id=None,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/users/signup-cohort")
    def signup_cohort_endpoint(
        months: int = 2,
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return signup_cohort(session, months)

    that_app.dependency_overrides[get_session] = lambda: db
    client = TestClient(that_app)
    response = client.get("/api/users/signup-cohort", params={"months": 2})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_created"] == 4, payload
    assert payload["total_local_only"] == 2, payload
    assert len(payload["series"]) == 2, payload
    assert sum(item["created"] for item in payload["series"]) == 4, payload
    assert sum(item["local_only"] for item in payload["series"]) == 2, payload
    print("PASS")