"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real orgs table through the app SQLAlchemy session and computes
organization age buckets in SQL.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org


_BUCKETS = ("0-7", "8-30", "31-90", "91-365", ">365")


def _age_days_expression(db: Session):
    """Return an age-in-days expression for the active SQLAlchemy dialect."""
    dialect_name = db.get_bind().dialect.name

    if dialect_name == "sqlite":
        return cast(
            func.floor(
                func.julianday(func.now()) - func.julianday(Org.created_at)
            ),
            Integer,
        )

    return cast(
        func.floor(
            func.extract("epoch", func.now() - Org.created_at) / 86400.0
        ),
        Integer,
    )


def get_org_created_at_age(db: Session) -> Dict[str, object]:
    """Return organization counts grouped by age bucket, plus date extremes."""
    age_days = _age_days_expression(db)

    bucket_expression = case(
        (age_days <= 7, "0-7"),
        (age_days <= 30, "8-30"),
        (age_days <= 90, "31-90"),
        (age_days <= 365, "91-365"),
        else_=">365",
    )

    rows = db.execute(
        select(bucket_expression.label("bucket"), func.count(Org.id))
        .group_by(bucket_expression)
    ).all()

    counts = {bucket: 0 for bucket in _BUCKETS}
    for bucket, count in rows:
        counts[bucket] = int(count)

    oldest, newest = db.execute(
        select(func.min(Org.created_at), func.max(Org.created_at))
    ).one()

    return {
        "total": sum(counts.values()),
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]}
            for bucket in _BUCKETS
        ],
        "oldest_org_created_at": oldest,
        "newest_org_created_at": newest,
    }


org_created_at_age = get_org_created_at_age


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
    Org.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    now = datetime.now()
    with TestSession() as session:
        session.add_all(
            [
                Org(id="age-1", name="One day old", created_at=now - timedelta(days=1)),
                Org(id="age-10", name="Ten days old", created_at=now - timedelta(days=10)),
                Org(id="age-60", name="Sixty days old", created_at=now - timedelta(days=60)),
                Org(id="age-730", name="Two years old", created_at=now - timedelta(days=730)),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/orgs/created-at-age")
    def created_at_age_endpoint(db: Session = Depends(get_session)):
        return get_org_created_at_age(db)

    response = TestClient(that_app).get("/api/orgs/created-at-age")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert sum(item["count"] for item in payload["buckets"]) == payload["total"]

    bucket_counts = {
        item["bucket"]: item["count"] for item in payload["buckets"]
    }
    assert bucket_counts["0-7"] >= 1
    assert bucket_counts[">365"] >= 1

    print("PASS")