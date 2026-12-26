from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


_BANDS = (
    "0-7d",
    "8-30d",
    "31-90d",
    "91-365d",
    "over-365d",
    "undated",
)


def _published_age_expression(db: Session):
    """Return published age in days using database date arithmetic."""
    if db.bind.dialect.name == "sqlite":
        return (
            func.julianday(func.current_timestamp())
            - func.julianday(VulnAdvisory.published_at)
        )
    return func.extract(
        "epoch", func.current_timestamp() - VulnAdvisory.published_at
    ) / 86400.0


def published_age_band_summary(db: Session) -> Dict[str, Any]:
    """Return advisory counts by publication age band and publication range."""
    age = _published_age_expression(db)
    band = case(
        (and_(age < 8), "0-7d"),
        (and_(age >= 8, age < 31), "8-30d"),
        (and_(age >= 31, age < 91), "31-90d"),
        (and_(age >= 91, age < 366), "91-365d"),
        (age >= 366, "over-365d"),
        else_="undated",
    )

    rows = db.execute(
        select(band, func.count())
        .select_from(VulnAdvisory)
        .group_by(band)
    ).all()
    counts = {name: 0 for name in _BANDS}
    for name, count in rows:
        counts[str(name)] = int(count)

    total, oldest, newest = db.execute(
        select(
            func.count(VulnAdvisory.id),
            func.min(VulnAdvisory.published_at),
            func.max(VulnAdvisory.published_at),
        )
    ).one()

    return {
        "bands": [{"band": name, "count": counts[name]} for name in _BANDS],
        "total": int(total),
        "oldest_published_at": oldest,
        "newest_published_at": newest,
    }


# Compatibility aliases for thin routers and direct contract consumers.
published_age_band_histogram = published_age_band_summary
get_published_age_band_summary = published_age_band_summary
get_published_age_band_data = published_age_band_summary
get_published_age_bands = published_age_band_summary


def _self_test() -> None:
    from datetime import datetime, timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/self-test")
    def self_test_route(db: Session = Depends(get_session)):
        return published_age_band_summary(db)

    now = datetime.utcnow()
    advisories = [
        VulnAdvisory(
            id="self-test-1",
            feed="self-test",
            source_url="https://example.invalid/1",
            published_at=now - timedelta(days=3),
        ),
        VulnAdvisory(
            id="self-test-2",
            feed="self-test",
            source_url="https://example.invalid/2",
            published_at=now - timedelta(days=3),
        ),
        VulnAdvisory(
            id="self-test-3",
            feed="self-test",
            source_url="https://example.invalid/3",
            published_at=now - timedelta(days=20),
        ),
        VulnAdvisory(
            id="self-test-4",
            feed="self-test",
            source_url="https://example.invalid/4",
            published_at=now - timedelta(days=200),
        ),
        VulnAdvisory(
            id="self-test-5",
            feed="self-test",
            source_url="https://example.invalid/5",
            published_at=None,
        ),
    ]

    with SessionLocal() as session:
        session.add_all(advisories)
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/self-test")
        assert response.status_code == 200
        payload = response.json()

    assert payload["total"] == 5
    band_counts = {item["band"]: item["count"] for item in payload["bands"]}
    assert band_counts["0-7d"] == 2
    assert band_counts["undated"] == 1


if __name__ == "__main__":
    _self_test()
    print("PASS")